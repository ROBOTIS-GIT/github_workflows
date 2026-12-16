"""Exercise the action and reusable workflow without a ROS installation or a GitHub runner."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[1]
ACTION = ROOT / 'clang-tidy'
WORKFLOW = ROOT / '.github/workflows/clang-tidy.yml'


class ClangTidyTest(unittest.TestCase):
    def setUp(self):
        workflow = yaml.safe_load(WORKFLOW.read_text())
        self.inputs = workflow[True]['workflow_call']['inputs']
        self.job = workflow['jobs']['analyze']
        self.steps = self.job['steps']
        self.action = yaml.safe_load((ACTION / 'action.yml').read_text())
        self.action_steps = self.action['runs']['steps']
        self.script = self.action_steps[-1]['run']
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / 'ros_ws'
        self.repo = self.workspace / 'src/repo'
        self.repo.mkdir(parents=True)
        self.build = self.workspace / 'build'
        self.build.mkdir()
        self.database = self.build / 'compile_commands.json'
        self.write_commands()

        self.tool('git', """
case " $* " in
  *" --name-only "*) printf '%s\\0' "$CHANGED" ;;
  *) printf '%s\\n' "$HUNKS" ;;
esac
""")
        self.tool('clang-tidy', """
printf '%s\\n' "$@"
exit "${TIDY_STATUS:-0}"
""")

    def write_commands(self):
        prefix = self.repo.relative_to(self.workspace)
        self.database.write_text(json.dumps([
            {'directory': str(self.build), 'file': '../' + path, 'command': 'c++ -c ' + path}
            for path in (f'{prefix}/main.cpp', f'{prefix}/other.cpp', f'{prefix}/third_party/lib.cpp',
                         'src/deps/sdk.cpp', 'build/generated.cpp', f'{prefix}/driver.c')
        ]))

    def tool(self, name, script):
        path = self.root / name
        path.write_text('#!/bin/bash\n' + script)
        path.chmod(0o755)

    def analyze(self, **overrides):
        env = dict(os.environ, PATH=str(self.root) + ':' + os.environ['PATH'],
                   GITHUB_WORKSPACE=str(self.root), GITHUB_ACTION_PATH=str(ACTION),
                   TIDY_WORKSPACE='ros_ws', SOURCE_DIR='src/repo',
                   CHECKS='-*,cppcoreguidelines-owning-memory', WARNINGS_AS_ERRORS='*',
                   BASE_SHA='base', CHANGED='main.cpp',
                   HUNKS='@@ -2 +2 @@\n@@ -6,0 +7,3 @@ function\n@@ -10,2 +12,0 @@')
        env.update(overrides)
        return subprocess.run(['bash', '-eo', 'pipefail', '-c', self.script], cwd=self.root,
                              env=env, text=True, capture_output=True)

    def test_default_merge_policy(self):
        self.assertEqual(self.inputs['ros_distro']['default'], 'jazzy')
        self.assertEqual(self.inputs['target_branch']['default'], 'main')
        self.assertFalse(self.inputs['merge_only']['default'])
        self.assertIn('inputs.ros_distro', self.job['container'])
        self.assertIn('github.event.pull_request.base.ref == inputs.target_branch', self.job['if'])
        self.assertIn("!inputs.merge_only && github.event.action != 'closed'", self.job['if'])
        self.assertIn("inputs.merge_only && github.event.action == 'closed' && "
                      "github.event.pull_request.merged == true", self.job['if'])

    def test_ros_ci_caller_enables_database_in_existing_job(self):
        section = (ROOT / 'README.md').read_text().split('### Use the existing ROS CI build')[1]
        build, action = yaml.safe_load(section.split('```yaml\n')[1].split('```')[0])
        self.assertIn('-DCMAKE_EXPORT_COMPILE_COMMANDS=ON', build['with']['extra-cmake-args'])
        self.assertEqual(action['uses'], 'ROBOTIS-GIT/github_workflows/clang-tidy@main')
        self.assertEqual(action['with']['workspace'],
                         '${{ steps.' + build['id'] + '.outputs.ros-workspace-directory-name }}')
        self.assertIn("github.base_ref == 'main'", action['if'])
        self.assertIn("matrix.ros_distribution == 'jazzy'", action['if'])

    def test_default_caller_checks_open_prs(self):
        section = (ROOT / 'README.md').read_text().split('### Build and check in a standalone workflow')[1]
        caller = yaml.safe_load(section.split('```yaml\n')[1].split('```')[0])
        trigger = caller[True]['pull_request']
        self.assertEqual(trigger['branches'], [self.inputs['target_branch']['default']])
        self.assertCountEqual(trigger['types'], ['opened', 'synchronize', 'reopened'])
        self.assertNotIn('if', caller['jobs']['clang-tidy'])

    def test_shell_and_checkout(self):
        for step in self.steps + self.action_steps:
            if 'run' in step:
                subprocess.run(['bash', '-n'], input=step['run'], text=True, check=True)
        checkout = next(step for step in self.steps if 'uses' in step)
        self.assertFalse(checkout['with']['persist-credentials'])
        self.assertEqual(checkout['with']['fetch-depth'], 0)
        self.assertIn('github.event.pull_request.merge_commit_sha', checkout['with']['ref'])

    def test_workflow_reuses_action_from_its_own_revision(self):
        tools, analyze = self.steps[-2:]
        self.assertEqual(tools['with']['repository'], '${{ job.workflow_repository }}')
        self.assertEqual(tools['with']['ref'], '${{ job.workflow_sha }}')
        self.assertFalse(tools['with']['persist-credentials'])
        self.assertEqual(analyze['uses'], './' + tools['with']['path'] + '/clang-tidy')
        self.assertEqual(analyze['with']['workspace'], '.')
        self.assertEqual(analyze['with']['source_dir'], 'src/repo')
        self.assertEqual(self.action['runs']['using'], 'composite')
        for key in ('checks', 'changed_lines_only', 'warnings_as_errors'):
            self.assertEqual(analyze['with'][key], '${{ inputs.' + key + ' }}')
            self.assertEqual(str(self.inputs[key]['default']).lower(),
                             self.action['inputs'][key]['default'].lower())

    def test_ros_ci_workspace_reuses_build(self):
        self.repo = self.workspace / 'src/abc123/robot'
        self.repo.mkdir(parents=True)
        (self.workspace / 'package.repo').write_text(
            'repositories:\n  abc123/robot:\n    type: git\n')
        self.write_commands()
        original = self.database.read_bytes()
        for name in ('colcon', 'cmake', 'vcs', 'rosdep', 'apt-get'):
            self.tool(name, 'exit 42')
        self.script = '\n'.join(step['run'] for step in self.action_steps)
        result = self.analyze(SOURCE_DIR='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.database.read_bytes(), original)
        self.assertIn(str(self.build), result.stdout.splitlines())
        self.assertIn(str(self.repo / 'main.cpp'), result.stdout.splitlines())
        self.assertNotIn('sdk.cpp', result.stdout)

    def test_source_detection_fails_closed(self):
        self.assertNotEqual(self.analyze(SOURCE_DIR='').returncode, 0)
        for repos in ({'repo': {}, 'deps': {}}, {'..': {}}):
            (self.workspace / 'package.repo').write_text(yaml.safe_dump({'repositories': repos}))
            self.assertNotEqual(self.analyze(SOURCE_DIR='').returncode, 0)

    def test_pr_limits_sources_and_propagates_failure(self):
        result = self.analyze(TIDY_STATUS='1')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('-warnings-as-errors=*', result.stdout)
        self.assertIn(str(self.repo / 'main.cpp'), result.stdout.splitlines())
        self.assertNotIn(str(self.repo / 'other.cpp'), result.stdout.splitlines())
        line_filter = next(a for a in result.stdout.splitlines() if a.startswith('-line-filter='))
        self.assertEqual(json.loads(line_filter.split('=', 1)[1]),
                         [{'name': str(self.repo / 'main.cpp'), 'lines': [[2, 2], [7, 9]]}])

    def test_header_change_checks_all_caller_sources(self):
        result = self.analyze(CHANGED='include/my header.hpp')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('my header.hpp', result.stdout)
        self.assertEqual({line for line in result.stdout.splitlines() if line.endswith('.cpp')},
                         {str(self.repo / 'main.cpp'), str(self.repo / 'other.cpp')})

    def test_full_run_and_report_mode(self):
        result = self.analyze(BASE_SHA='', WARNINGS_AS_ERRORS='')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('-line-filter', result.stdout)
        self.assertNotIn('-warnings-as-errors=*', result.stdout)
        self.assertEqual({line for line in result.stdout.splitlines() if line.endswith('.cpp')},
                         {str(self.repo / 'main.cpp'), str(self.repo / 'other.cpp')})

    def test_unrelated_changes_skip_analysis(self):
        for change in ('README.md', 'third_party/lib.cpp', 'other_package/unbuilt.cpp'):
            with self.subTest(change=change):
                result = self.analyze(CHANGED=change, TIDY_STATUS='1')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('No changed C++ lines', result.stdout)

    def test_missing_or_empty_database_fails(self):
        self.database.unlink()
        self.assertNotEqual(self.analyze().returncode, 0)
        self.database.write_text('[]')
        self.assertNotEqual(self.analyze().returncode, 0)
