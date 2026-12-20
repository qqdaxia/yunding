import hashlib, json, os
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
items = []
for base in ['store', 'eval', 'reports', 'src', 'experiments', 'docs']:
    for d, dirs, fs in os.walk(os.path.join(ROOT, base)):
        dirs[:] = [x for x in dirs if x not in ('item_cache', '__pycache__')]
        for f in sorted(fs):
            p = os.path.join(d, f)
            if f == 'manifest.json': continue
            items.append({'path': os.path.relpath(p, ROOT), 'bytes': os.path.getsize(p),
                          'sha256': hashlib.sha256(open(p, 'rb').read()).hexdigest()})
items.sort(key=lambda x: x['path'])
json.dump({'files': items}, open(os.path.join(ROOT, 'manifest.json'), 'w'), indent=1)
print('manifest', len(items), 'files')
