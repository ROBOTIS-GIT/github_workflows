"""Run clang-tidy against a completed colcon or CMake build."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess


SOURCES = {'.cpp', '.cc', '.cxx', '.c++', '.C'}
HEADERS = {'.h', '.hh', '.hpp', '.hxx', '.ipp', '.inl', '.tpp'}
EXCLUDED = {'third_party', 'third-party', 'vendor', 'external', 'build', 'install', '_deps'}


def source_root(workspace, source_dir):
    if source_dir:
        return (workspace / source_dir).resolve()

    # action-ros-ci imports the caller under src/<random prefix>/<repository>.
    manifest = workspace / 'package.repo'
    if not manifest.is_file():
        raise SystemExit('::error::Missing package.repo. Set source_dir to the source checkout.')

    import yaml  # Installed with vcstool in ROS workspaces.

    repos = yaml.safe_load(manifest.read_text())['repositories']
    if len(repos) != 1:
        raise SystemExit('::error::Expected one repository in package.repo. Set source_dir explicitly.')
    src = workspace / 'src'
    root = (src / next(iter(repos))).resolve()
    if not root.is_relative_to(src) or root == src:
        raise SystemExit('::error::Invalid checkout path in package.repo.')
    return root


def owned(root, path):
    return path.is_relative_to(root) and EXCLUDED.isdisjoint(path.relative_to(root).parts)


def changed_lines(root, base):
    # ROS CI builds the PR head. A merge base keeps unrelated base-branch edits out.
    def diff(*options):
        return subprocess.check_output(
            ['git', '-c', f'safe.directory={root}', '--literal-pathspecs', 'diff',
             '--no-ext-diff', '--no-color', '--no-renames', f'{base}...HEAD', *options],
            cwd=root)

    changed = {}
    for name in diff('--name-only', '--diff-filter=AM', '-z').split(b'\0'):
        path = (root / os.fsdecode(name)).resolve()
        if not owned(root, path) or path.suffix not in SOURCES | HEADERS:
            continue
        patch = diff('-U0', '--', name)
        ranges = []
        for start, size in re.findall(rb'^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@', patch, re.M):
            if size != b'0':
                ranges.append([int(start), int(start) + int(size or 1) - 1])
        if ranges:
            changed[path] = ranges
    return changed


def main():
    workspace = (Path(os.environ['GITHUB_WORKSPACE']) / os.environ['TIDY_WORKSPACE']).resolve()
    database = workspace / 'build/compile_commands.json'
    if not database.is_file():
        raise SystemExit(f'::error::Missing {database}. Build with -DCMAKE_EXPORT_COMPILE_COMMANDS=ON.')

    root = source_root(workspace, os.environ['SOURCE_DIR'])
    files = set()
    for entry in json.loads(database.read_text()):
        path = (Path(entry['directory']) / entry['file']).resolve()
        if owned(root, path) and path.suffix in SOURCES:
            files.add(path)
    if not files:
        raise SystemExit(f'::error::No C++ compile commands matched {root}.')

    args = ['clang-tidy', '-p', database.parent, '-quiet', '-checks=' + os.environ['CHECKS'],
            '-header-filter=^' + re.escape(str(root)) + '/',
            '-warnings-as-errors=' + os.environ['WARNINGS_AS_ERRORS']]
    if os.environ['BASE_SHA']:
        changed = changed_lines(root, os.environ['BASE_SHA'])
        # Headers need the flags and context of their including translation units.
        if not any(path.suffix in HEADERS for path in changed):
            files.intersection_update(changed)
        if not files:
            print('No changed C++ lines in the selected targets.')
            return 0
        filters = [{'name': str(path), 'lines': lines} for path, lines in changed.items()]
        args.append('-line-filter=' + json.dumps(filters))

    # Humble's run-clang-tidy wrapper lacks -warnings-as-errors.
    def check(path):
        return subprocess.call([*args, path])

    print(f'C++ files to check: {len(files)}', flush=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(check, sorted(files)))
    return int(any(results))


if __name__ == '__main__':
    raise SystemExit(main())
