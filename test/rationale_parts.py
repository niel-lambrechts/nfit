"""Reading a rationale file by its sections (v10 B9).

The rationale is written in its reading order: the report identity, the CPU and Pool Plan (summary,
actions, frame, pools, LPARs), VIOS Pairs and PowerHA Roles, the detail of each LPAR, and Key
Terminology last. A test reads a section by its title, never by what happens to follow it.

The full derivation of each LPAR's other profiles is in the profiles file written beside the rationale
(v10 B9b): a test that reads what any profile states reads the two together, with whole().
"""
import os

RULE = '=' * 70


def profiles_path(path):
    """The profiles file of a rationale: the same name, .profiles.txt for .log."""
    path = str(path)
    return (path[:-4] if path.endswith('.log') else path) + '.profiles.txt'


def whole(path):
    """The rationale with its profiles file after it, where one was written: every profile of every LPAR."""
    with open(str(path), encoding='utf-8') as fh:
        text = fh.read()
    beside = profiles_path(path)
    if os.path.exists(beside):
        with open(beside, encoding='utf-8') as fh:
            text += fh.read()
    return text


def section(text, title):
    """One section, from its banner to the next section's banner (or the end of the plan and role sections)."""
    start = text.index('\n' + RULE + '\n' + title)
    body = text.index('\n' + RULE + '\n', start + len(RULE) + 2 + len(title)) + len(RULE) + 2
    ends = [e for e in (text.find('\n' + RULE + '\n', body), text.find('\n' + '-' * 70 + '\nAdaptive Threshold Calculation', body),
                        text.find('\n' + '#' * 70 + '\n', body)) if e >= 0]
    return text[start:min(ends) if ends else len(text)]


def sections(text, *titles):
    """The named sections that are present, in the order asked for."""
    return ''.join(section(text, title) for title in titles if ('\n' + RULE + '\n' + title) in text)


def plan(text):
    """The CPU and Pool Plan with the role sections that follow it: everything before the detail of each LPAR."""
    start = text.index('\n' + RULE + '\nCPU and Pool Plan\n')
    ends = [e for e in (text.find('\n' + '-' * 70 + '\nAdaptive Threshold Calculation', start), text.find('\n' + '#' * 70 + '\n', start),
                        text.find('\nKey Terminology Reference', start)) if e >= 0]
    return text[start:min(ends) if ends else len(text)]


def terminology(text):
    """Key Terminology: the reference at the end of the file."""
    return text[text.index('\nKey Terminology Reference'):]


def table_status(table, names):
    """The status of each row of the LPAR table, whole: {name: status}. A long status continues on the
    lines below its row, under its own column (v10 step 2a)."""
    import re
    row = re.compile(r'^  (\S+)\s+(\S+)\s+(\S+) / (\S+)\s+(\S+) / (\S+)\s+(\S+) / (\S+)\s+(\S.*)$')
    out, last = {}, None
    for line in table.split('\n'):
        m = row.match(line)
        if m and m.group(1) in names:
            last = m.group(1)
            out[last] = m.group(9)
        elif last is not None and re.match(r' {10,}\S', line):
            out[last] += ' ' + line.strip()
        else:
            last = None
    return {k: ' '.join(v.split()) for k, v in out.items()}

