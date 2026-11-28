"""Reading a rationale file by its sections (v10 B9).

The rationale is written in its reading order: the report identity, the CPU and Pool Plan (summary,
actions, frame, pools, LPARs), VIOS Pairs and PowerHA Roles, the detail of each LPAR, and Key
Terminology last. A test reads a section by its title, never by what happens to follow it.
"""
RULE = '=' * 70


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
