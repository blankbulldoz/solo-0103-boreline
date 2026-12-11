from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / 'web'
STATIC = {
    '': ('index.html', 'text/html; charset=utf-8'),
    'workbench.css': ('workbench.css', 'text/css; charset=utf-8'),
    **{name: (name, 'text/javascript; charset=utf-8') for name in
       ('workbench.js', 'network.js', 'slot.js', 'present.js', 'artifact.js', 'bench.js',
        'operations.js', 'handover.js')},
}


def asset(route):
    if route in STATIC:
        filename, mime = STATIC[route]
        return (WEB / filename).read_bytes(), mime
    return None
