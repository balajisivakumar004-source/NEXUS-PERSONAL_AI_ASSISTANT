import re

with open('ultron_hud.html', 'r', encoding='utf-8') as f:
    lines = f.readlines()

page_lines = []
for idx, line in enumerate(lines, 1):
    if 'id="page-' in line:
        page_lines.append((idx, line.strip()))

print("Found page elements:")
for idx, line in page_lines:
    print(f"Line {idx}: {line}")

# Check div balancing between pages
for i in range(len(page_lines)):
    start_line = page_lines[i][0]
    end_line = page_lines[i+1][0] if i+1 < len(page_lines) else len(lines)
    page_content = "".join(lines[start_line-1:end_line-1])
    
    # Simple tag counting
    opens = len(re.findall(r'<div\b', page_content, re.IGNORECASE))
    closes = len(re.findall(r'</div>', page_content, re.IGNORECASE))
    print(f"\nPage {page_lines[i][1][:30]} (Lines {start_line}-{end_line}): opens={opens}, closes={closes}, net={opens-closes}")
