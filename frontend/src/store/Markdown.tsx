/* A design's description as the store shows it: the same marks (headings, lists, quotes, tables, code, bold, italic,
 * struck), nothing else. It makes elements, never HTML, so what a stranger wrote stays text; a link keeps its words and
 * loses its address, and a picture is only one of the design's own photos. @req HA-281 */
import type { ComponentChildren } from "preact";

const INLINE = /`([^`]+)`|!\[([^\]]*)\]\([^)]*\)|\[([^\]]+)\]\([^)]*\)|\*\*(.+?)\*\*|__(.+?)__|~~(.+?)~~|\*([^*\s](?:.*?[^*\s])?)\*|(?<![\w_])_([^_\s](?:.*?[^_\s])?)_(?![\w_])|\\([\\`*_{}[\]()#+\-.!|~>])| {2,}\n|\\\n/s;

function inline(text: string, deep = 0): ComponentChildren[] {
  const out: ComponentChildren[] = [];
  while (text) {
    const m = deep < 8 ? INLINE.exec(text) : null;
    if (!m) { out.push(text); break; }
    if (m.index) out.push(text.slice(0, m.index));
    const [all, code, , link, strong, strong2, struck, em, em2, escaped] = m;
    if (code !== undefined) out.push(<code>{code}</code>);
    else if (link !== undefined) out.push(...inline(link, deep + 1));
    else if (strong ?? strong2) out.push(<strong>{inline((strong ?? strong2)!, deep + 1)}</strong>);
    else if (struck !== undefined) out.push(<s>{inline(struck, deep + 1)}</s>);
    else if (em ?? em2) out.push(<em>{inline((em ?? em2)!, deep + 1)}</em>);
    else if (escaped !== undefined) out.push(escaped);
    else if (all.endsWith("\n")) out.push(<br />);
    text = text.slice(m.index + all.length);
  }
  return out;
}

const BULLET = /^(\s*)(?:([-*+])|(\d{1,9})[.)])\s+(.*)$/;
const RULE = /^\s*(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/;
const cells = (line: string) => line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());

function blocks(lines: string[], deep = 0): ComponentChildren[] {
  const out: ComponentChildren[] = [];
  let i = 0;
  const starts = (l: string) => /^\s*(?:#{1,6}\s|>|```)/.test(l) || RULE.test(l) || BULLET.test(l);
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const head = /^\s*(#{1,6})\s+(.*?)\s*#*$/.exec(line);
    if (head) {
      const H = `h${Math.min(6, head[1].length + 2)}` as "h3"; // the page around it has the first two levels
      out.push(<H>{inline(head[2])}</H>);
      i++;
    } else if (/^\s*```/.test(line)) {
      const code: string[] = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) code.push(lines[i]);
      i++;
      out.push(<pre><code>{code.join("\n")}</code></pre>);
    } else if (RULE.test(line)) {
      out.push(<hr />);
      i++;
    } else if (/^\s*>/.test(line) && deep < 4) {
      const inner: string[] = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) inner.push(lines[i].replace(/^\s*>\s?/, ""));
      out.push(<blockquote>{blocks(inner, deep + 1)}</blockquote>);
    } else if (BULLET.test(line) && deep < 6) {
      const [, lead, mark] = BULLET.exec(line)!;
      const items: string[][] = [];
      for (; i < lines.length; i++) {
        const m = BULLET.exec(lines[i]);
        if (m && m[1].length <= lead.length && !!m[2] === !!mark) items.push([m[4]]);
        else if (lines[i].trim() && (/^\s+/.test(lines[i]) || !starts(lines[i]))) items[items.length - 1].push(lines[i].replace(/^\s{1,4}/, ""));
        else break;
      }
      const L = mark ? "ul" : "ol";
      out.push(<L>{items.map(([first, ...rest]) => <li>{inline([first, ...rest.filter((l) => !BULLET.test(l))].join("\n"))}{rest.some((l) => BULLET.test(l)) && blocks(rest.filter((l) => BULLET.test(l)), deep + 1)}</li>)}</L>);
    } else if (line.includes("|") && /^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1] ?? "")) {
      const headCells = cells(line), rows: string[][] = [];
      for (i += 2; i < lines.length && lines[i].includes("|"); i++) rows.push(cells(lines[i]));
      out.push(<table><thead><tr>{headCells.map((c) => <th>{inline(c)}</th>)}</tr></thead><tbody>{rows.map((r) => <tr>{headCells.map((_, n) => <td>{inline(r[n] ?? "")}</td>)}</tr>)}</tbody></table>);
    } else {
      const para = [line];
      for (i++; i < lines.length && lines[i].trim() && !starts(lines[i]); i++) para.push(lines[i]);
      out.push(<p>{inline(para.join("\n").trim())}</p>);
    }
  }
  return out;
}

export function Markdown({ text }: { text: string }) {
  return <div class="md">{blocks(text.replace(/\r\n?/g, "\n").split("\n"))}</div>;
}
