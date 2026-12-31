"""启动前依赖自检：缺什么直接报，不在链路中段炸。"""
import importlib, os, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

def main():
    req = os.path.join(ROOT, 'requirements.txt')
    need = []
    if os.path.exists(req):
        for line in open(req):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            need.append(line.split('==')[0].split('>=')[0].strip())
    missing = []
    for name in need:
        try:
            importlib.import_module(name)
        except Exception as e:
            missing.append('%s (%s)' % (name, type(e).__name__))
    if missing:
        print('PREFLIGHT_FAIL missing: ' + ', '.join(missing))
        print('install: python3 -m pip install -r requirements.txt')
        return 1
    import patch_calendar_check
    cfails = patch_calendar_check.check_all(root=ROOT)
    if cfails:
        for f in cfails:
            print(f)
        print('PREFLIGHT_FAIL calendar_check %d' % len(cfails))
        return 2
    print('PREFLIGHT_OK %d deps' % len(need))
    return 0

if __name__ == '__main__':
    sys.exit(main())
