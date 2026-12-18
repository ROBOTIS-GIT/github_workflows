import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml


WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/ros-lint.yml'
STEPS = yaml.safe_load(WORKFLOW.read_text())['jobs']['ament_lint']['steps']


class RosLintTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / 'interfaces').mkdir()
        (self.root / 'src/driver').mkdir(parents=True)
        # Match colcon's package names even when the directories differ.
        colcon = self.root / 'colcon'
        colcon.write_text("""#!/bin/sh
case "$*" in
    'list --names-only') printf 'msgs\\nmotor\\n' ;;
    'list --paths-only --packages-select msgs') echo interfaces ;;
    'list --paths-only --packages-select motor') echo src/driver ;;
    'list --paths-only --packages-select msgs motor') printf 'interfaces\\nsrc/driver\\n' ;;
    *) exit 1 ;;
esac
""")
        colcon.chmod(0o755)

    def select(self, packages):
        output = self.root / 'output'
        output.write_text('')
        script = next(step['run'] for step in STEPS if step.get('id') == 'packages')
        subprocess.run(
            ['python3', '-c', script], cwd=self.root, check=True,
            env={**os.environ, 'PACKAGES': packages, 'GITHUB_OUTPUT': str(output),
                 'PATH': str(self.root) + os.pathsep + os.environ['PATH']},
        )
        return dict(line.split('=', 1) for line in output.read_text().splitlines())

    def test_only_selected_packages_count(self):
        (self.root / 'interfaces/example.msg').touch()
        (self.root / 'src/driver/motor.cpp').touch()
        self.assertEqual(self.select('msgs'), {
            'names': 'msgs', 'has_cpp': 'false', 'has_python': 'false',
            'has_cmake': 'false', 'has_xml': 'false',
        })
        (self.root / 'interfaces/package.xml').touch()
        (self.root / 'interfaces/CMakeLists.txt').touch()
        (self.root / 'src/driver/motor.launch.py').touch()
        self.assertEqual(self.select('*'), {
            'names': 'msgs motor', 'has_cpp': 'true', 'has_python': 'true',
            'has_cmake': 'true', 'has_xml': 'true',
        })

    def test_independent_file_types(self):
        for filename, kind in [
            ('CMakeLists.txt', 'cmake'), ('module.cmake', 'cmake'),
            ('Config.CMAKE.in', 'cmake'), ('package.xml', 'xml'),
            ('node.launch.py', 'python'), ('driver.c', 'cpp'),
        ]:
            with self.subTest(filename=filename):
                path = self.root / 'src/driver' / filename
                path.touch()
                outputs = self.select('motor')
                self.assertEqual({k for k, v in outputs.items() if v == 'true'}, {'has_' + kind})
                path.unlink()

    def test_headers_and_ignored_directories(self):
        root = self.root / 'src/driver'
        for name in ['.cache', '_build', 'ignored']:
            (root / name).mkdir()
            (root / name / 'test.c').touch()
        (root / 'ignored/AMENT_IGNORE').touch()
        self.assertEqual(self.select('motor')['has_cpp'], 'false')
        (root / 'motor.hpp').touch()
        self.assertEqual(self.select('motor')['has_cpp'], 'true')

    def test_linter_conditions(self):
        conditions = {step['with']['linter']: step.get('if', '')
                      for step in STEPS if 'linter' in step.get('with', {})}
        gates = {
            'cppcheck': 'cpp', 'cpplint': 'cpp', 'uncrustify': 'cpp',
            'flake8': 'python', 'pep257': 'python', 'lint_cmake': 'cmake',
            'xmllint': 'xml', 'copyright': None,
        }
        self.assertEqual(conditions.keys(), gates.keys())
        for name, kind in gates.items():
            condition = "!cancelled() && steps.packages.outcome == 'success'"
            if kind:
                condition += f" && steps.packages.outputs.has_{kind} == 'true'"
            self.assertEqual(conditions[name], '${{ ' + condition + ' }}', name)
