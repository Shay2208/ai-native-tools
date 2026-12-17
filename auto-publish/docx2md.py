# docx2md.py — docx 转markdown（标题/段落/列表/简单表格）
# 用法: python docx2md.py <file.docx>
import sys, re
from docx import Document

def main():
    doc = Document(sys.argv[1])
    out = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "").lower()
        m = re.search(r"heading (\d)|标题 (\d)", style)
        if m:
            lvl = int(m.group(1) or m.group(2))
            out.append("#" * lvl + " " + text)
        elif "list bullet" in style:
            out.append("- " + text)
        elif "list number" in style:
            out.append("1. " + text)
        else:
            out.append(text)
    for table in doc.tables:
        for i, row in enumerate(table.rows):
            cells = [c.text.strip().replace("|", "\\|") for c in row.cells]
            out.append("| " + " | ".join(cells) + " |")
            if i == 0:
                out.append("|" + "---|" * len(cells))
    print("\n\n".join(out))

if __name__ == "__main__":
    main()
