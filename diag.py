# -*- coding: utf-8 -*-
import os, traceback

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'update_data.py')
with open(p, 'r', encoding='utf-8') as f:
    lines = f.readlines()

print('總行數:', len(lines))
print('是否包含 main():', any('def main(' in l for l in lines))
print('檔尾最後 5 行:\n' + ''.join(lines[-5:]))

try:
    import update_data as ud
    cfg = ud.load_json(ud.CONFIG_FILE, {})
    hist = ud.load_json(ud.HISTORY_FILE, {})
    deals = ud.fetch_deals(hist, cfg)
    print('測試抓取 deals 筆數:', len(deals))
except Exception:
    traceback.print_exc()

os.remove(__file__)
