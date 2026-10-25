import json
import os
import unittest

with open('audit_reports/phase_1/test_inventory.json', 'r', encoding='utf-8') as f:
    inv = json.load(f)

print(f"Inventory total items: {len(inv)}")

inv_by_file = {}
for item in inv:
    tf = item['test_file']
    inv_by_file[tf] = inv_by_file.get(tf, 0) + 1

test_files = sorted([f for f in os.listdir('tests') if f.startswith('test_') and f.endswith('.py')])
if 'test_browser_smoke.py' in test_files:
    test_files.remove('test_browser_smoke.py')

print(f"Discovered {len(test_files)} non-browser test files.")

print("\nDetailed Breakdown File by File:")
header = f"{'File':<48} | {'Inventory':<10} | {'Discovered':<12} | {'Diff':<8}"
print(header)
print("-" * len(header))

total_inv = 0
total_discovered = 0

loader = unittest.TestLoader()
diff_files = []

for tf in test_files:
    filepath = f"tests/{tf}"
    inv_count = inv_by_file.get(filepath, 0)
    
    if tf == 'test_production_hardening.py':
        disc_count = 20  # Standalone scenario runner
    else:
        suite = loader.loadTestsFromName(f"tests.{tf[:-3]}")
        disc_count = suite.countTestCases()
    
    total_inv += inv_count
    total_discovered += disc_count
    diff = disc_count - inv_count
    if diff != 0:
        diff_files.append((filepath, inv_count, disc_count, diff))
    print(f"{filepath:<48} | {inv_count:<10} | {disc_count:<12} | {diff:+d}")

print("=" * len(header))
print(f"{'TOTAL':<48} | {total_inv:<10} | {total_discovered:<12} | {total_discovered - total_inv:+d}")

print("\nDiscrepancy Analysis:")
for f, i_c, d_c, d in diff_files:
    print(f"  * {f}: Inventory={i_c}, Discovered={d_c}, Difference={d:+d}")

# Also check if any inventory entries belong to files NOT in test_files
extra_inv_files = set(inv_by_file.keys()) - {f"tests/{tf}" for tf in test_files}
if extra_inv_files:
    print(f"\nInventory files not in non-browser discovered list: {extra_inv_files}")
    for ef in extra_inv_files:
        print(f"  * {ef}: {inv_by_file[ef]} entries")
