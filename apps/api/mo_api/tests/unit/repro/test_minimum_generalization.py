import re
import subprocess
import sys

from mo_api.repro.minimum_validation import propose


def test_script_arguments_and_documented_output_block(tmp_path):
    (tmp_path / 'demo.py').write_text('import argparse\np = argparse.ArgumentParser()\np.add_argument("--n", type=int)\nprint(p.parse_args().n * 2)\n')
    (tmp_path / 'README.md').write_text('```bash\npython demo.py --n 3\n```\nExpected output:\n```text\n6\n```\n')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'proposed'
    assert target['argv'] == ['python', 'demo.py', '--n', '3']
    output = subprocess.run([sys.executable, *target['argv'][1:]], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert output.returncode == 0 and re.search(target['stdout_regex'], output.stdout)


def test_module_relative_imports_and_from_package_import(tmp_path):
    pkg = tmp_path / 'algorithm'
    pkg.mkdir()
    (pkg / '__init__.py').write_text('from . import core\n')
    (pkg / 'core.py').write_text('VALUE = 6\n')
    (pkg / '__main__.py').write_text('from .core import VALUE\nprint(VALUE)\n')
    (tmp_path / 'README.md').write_text('```sh\npython -m algorithm\n```\nOutput:\n```\n6\n```\n')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'proposed'
    assert set(target['source_files']) == {'README.md', 'algorithm/__init__.py', 'algorithm/__main__.py', 'algorithm/core.py'}
    output = subprocess.run([sys.executable, *target['argv'][1:]], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert output.returncode == 0 and re.search(target['stdout_regex'], output.stdout)


def test_src_layout_and_dependencies_become_preparation_conditions(tmp_path):
    pkg = tmp_path / 'src' / 'algorithm'
    pkg.mkdir(parents=True)
    (pkg / '__init__.py').write_text('from .core import estimate\n')
    (pkg / 'core.py').write_text('import numpy as np\ndef estimate():\n    return np.mean([1, 2, 3])\n')
    (tmp_path / 'README.md').write_text('```python\nfrom algorithm import estimate\nprint(estimate()) # prints 2.0\n```\n')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'proposed'
    assert 'src/algorithm/core.py' in target['source_files']
    assert any('numpy' in item for item in proposal['inputs'])
    assert any('src' in item for item in proposal['inputs'])


def test_os_import_is_not_itself_a_reason_to_refuse(tmp_path):
    (tmp_path / 'README.md').write_text('```python\nimport os\nprint("ready") # prints ready\n```\n')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'proposed' and target


def test_no_invented_output_from_unrelated_fence(tmp_path):
    (tmp_path / 'demo.py').write_text('print(42)\n')
    (tmp_path / 'README.md').write_text('```sh\npython demo.py\n```\nNext example:\n```python\nprint(42)\n```\n')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'needs_input' and target is None


def test_equals_quoted_argument_is_a_single_literal(tmp_path):
    (tmp_path / 'demo.py').write_text('import argparse\np = argparse.ArgumentParser()\np.add_argument("--label")\nprint(p.parse_args().label)\n')
    (tmp_path / 'README.md').write_text('```sh\npython demo.py --label="hello world"\n```\nOutput:\n```text\nhello world\n```\n')
    _, target = propose(tmp_path, '.')
    assert target['argv'] == ['python', 'demo.py', '--label=hello world']
    output = subprocess.run([sys.executable, *target['argv'][1:]], cwd=tmp_path, capture_output=True, text=True, timeout=10)
    assert output.returncode == 0 and re.search(target['stdout_regex'], output.stdout)
