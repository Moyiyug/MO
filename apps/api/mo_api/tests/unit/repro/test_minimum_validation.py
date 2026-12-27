import re

from mo_api.repro.minimum_validation import propose


def test_binds_documented_outputs_and_checked_local_imports(tmp_path):
    (tmp_path / 'demo').mkdir()
    (tmp_path / 'demo' / 'engine.py').write_text('class Value:\n    pass\n', encoding='utf-8')
    (tmp_path / 'README.md').write_text(
        '# Demo\n```python\nfrom demo.engine import Value\na = Value()\n'
        'print("score", 2)  # prints score 2\nprint(3.1)  # prints 3.1, rounded\n```\n', encoding='utf-8')

    proposal, target = propose(tmp_path, '.')

    assert proposal['status'] == 'proposed'
    assert proposal['expected_output'] == ['score 2', '3.1']
    assert target['source_ref'] == 'README.md:3-6'
    assert target['source_files'] == ['README.md', 'demo/engine.py']
    assert target['argv'][:2] == ['python', '-c']
    assert re.search(target['stdout_regex'], 'score 2\n3.1\n')
    assert not re.search(target['stdout_regex'], 'score 2\n31\n')
    assert not re.search(target['stdout_regex'], 'wrong\nscore 2\n3.1\n')


def test_reports_missing_input_instead_of_guessing(tmp_path):
    (tmp_path / 'README.md').write_text(
        '```python\nimport torch\nprint(torch.__version__)\n```\n', encoding='utf-8')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'needs_input' and target is None


def test_third_party_dependency_in_local_source_is_reported(tmp_path):
    (tmp_path / 'engine.py').write_text('import torch\n', encoding='utf-8')
    (tmp_path / 'README.md').write_text(
        '```python\nimport engine\nprint(42) # prints 42\n```\n', encoding='utf-8')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'proposed' and target is not None
    assert any('torch' in item for item in proposal['inputs'])


def test_documented_script_uses_repository_working_directory(tmp_path):
    project = tmp_path / 'package'
    project.mkdir()
    (project / 'README.md').write_text('```bash\npython example.py\n```\n', encoding='utf-8')
    (project / 'example.py').write_text('print("OK") # prints OK\n', encoding='utf-8')
    proposal, target = propose(tmp_path, 'package')
    assert proposal['status'] == 'proposed' and target['argv'] == ['python', 'example.py']
    assert target['cwd'] == 'package'
    assert target['source_files'] == ['package/README.md', 'package/example.py']


def test_ignores_host_paths_even_when_the_command_looks_documented(tmp_path):
    (tmp_path / 'README.md').write_text('```bash\npython /outside.py\n```\n', encoding='utf-8')
    proposal, target = propose(tmp_path, '.')
    assert proposal['status'] == 'needs_input' and target is None
