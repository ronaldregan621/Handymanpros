"""FAQPage JSON-LD vs visible FAQ, on every page.

Visible FAQ patterns on this site:
  A) .faq-item containing .faq-q and .faq-a
  B) details.faq-item with <summary> (minus .faq-plus) and .faq-answer
Visible content is the source of truth.

Usage (needs beautifulsoup4 + lxml):
  faq_schema_check.py <repo> --check        report mismatches (exit 1 if any)
  faq_schema_check.py <repo> --fix          rewrite FAQPage nodes from the visible FAQ; remove FAQPage when no visible FAQ
"""
import copy, json, os, re, sys
from bs4 import BeautifulSoup, NavigableString

ROOT, MODE = sys.argv[1], sys.argv[2]
LD_RE = re.compile(r'(<script type="application/ld\+json">)(\s*)(.*?)(\s*)(</script>)', re.S)
BLOCK = ('p', 'li', 'br', 'div', 'ul', 'ol', 'h3', 'h4', 'tr', 'td', 'th', 'table')


def text(el):
    el = copy.copy(el)
    for x in el.select('.faq-plus'):
        x.decompose()
    for x in el.find_all(BLOCK):
        x.insert_after(NavigableString(' '))
        if x.name != 'br':
            x.insert_before(NavigableString(' '))
    return re.sub(r'\s+', ' ', el.get_text('')).strip()


def norm(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def rest_after(item, q):
    """Answer = everything in the item after the question element."""
    parts, seen = [], False
    for ch in item.children:
        if ch is q:
            seen = True
            continue
        if seen:
            parts.append(text(ch) if hasattr(ch, 'name') and ch.name else re.sub(r'\s+', ' ', str(ch)))
    return norm(' '.join(parts))


def visible_faqs(soup):
    out = []
    for item in soup.select('.faq-item'):
        q, a = item.select_one('.faq-q'), item.select_one('.faq-a')
        if q is not None and a is not None:
            out.append((text(q), text(a)))
            continue
        s, a2 = item.find('summary'), item.select_one('.faq-answer')
        if s is not None and a2 is not None:
            out.append((text(s), text(a2)))
            continue
        h = item.find(['h3', 'h4'], recursive=False)
        if h is not None:
            out.append((text(h), rest_after(item, h)))
    for qa in soup.select('.qa'):
        cur, ans = None, []
        for ch in qa.children:
            if not getattr(ch, 'name', None):
                continue
            if ch.name in ('h3', 'h4'):
                if cur is not None:
                    out.append((text(cur), norm(' '.join(ans))))
                cur, ans = ch, []
            elif cur is not None:
                ans.append(text(ch))
        if cur is not None:
            out.append((text(cur), norm(' '.join(ans))))
    return out


def faq_nodes(graph):
    return [n for n in graph if isinstance(n, dict) and n.get('@type') == 'FAQPage']


def schema_faqs(node):
    me = node.get('mainEntity', [])
    me = me if isinstance(me, list) else [me]
    return [(norm(q.get('name')), norm((q.get('acceptedAnswer') or {}).get('text'))) for q in me]


def pages():
    for dp, dn, fn in os.walk(ROOT):
        r = os.path.relpath(dp, ROOT)
        if r.startswith(('.git', '.claude', 'research', 'drafts')) or 'index.html' not in fn:
            continue
        yield ('/' if r == '.' else f'/{r}/'), os.path.join(dp, 'index.html')


bad, fixed, removed, checked = [], 0, 0, 0
for rel, f in sorted(pages()):
    h = open(f, encoding='utf-8').read()
    m = LD_RE.search(h)
    if not m:
        continue
    data = json.loads(m.group(3))
    graph = data.get('@graph') if isinstance(data, dict) else None
    if graph is None:
        bad.append((rel, 'no @graph'))
        continue
    soup = BeautifulSoup(h, 'lxml')
    vis = visible_faqs(soup)
    nodes = faq_nodes(graph)
    if not nodes and not vis:
        continue
    checked += 1
    sch = schema_faqs(nodes[0]) if nodes else []
    ok = len(nodes) <= 1 and (sch == vis if vis else not nodes)
    if MODE == '--check':
        if not ok:
            if not nodes:
                why = 'visible FAQ but no FAQPage node'
            elif not vis:
                why = 'FAQPage node but no visible FAQ'
            else:
                why = f'schema {len(sch)} vs visible {len(vis)}'
            bad.append((rel, why))
        continue
    # --fix
    if ok:
        continue
    if not vis:
        data['@graph'] = [n for n in graph if not (isinstance(n, dict) and n.get('@type') == 'FAQPage')]
        removed += 1
    elif nodes:
        node = nodes[0]
        node['mainEntity'] = [{'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in vis]
        data['@graph'] = [n for n in graph if not (isinstance(n, dict) and n.get('@type') == 'FAQPage' and n is not node)]
        fixed += 1
    else:
        bad.append((rel, 'visible FAQ but no FAQPage node (left as is)'))
        continue
    txt = json.dumps(data, indent=2, ensure_ascii=False).replace('</', '<\\/')
    json.loads(txt.replace('<\\/', '</'))
    h = h[:m.start(3)] + txt + h[m.end(3):]
    open(f, 'w', encoding='utf-8').write(h)

if MODE == '--check':
    for b in bad:
        print('MISMATCH', *b)
    print(f'pages with FAQ schema or visible FAQ: {checked}; mismatches: {len(bad)}')
    sys.exit(1 if bad else 0)
print(f'fixed {fixed}, FAQPage removed {removed}, left {len(bad)}')
for b in bad:
    print('LEFT', *b)
