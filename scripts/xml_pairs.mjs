// Regenerate tests/fixtures/xml_pairs.json from a display-fleet checkout: every committed
// LumiLang document, as lumilangxml.js writes it in XML and reads it back.
//     node scripts/xml_pairs.mjs /path/to/lumilang | gzip -9n > tests/fixtures/xml_pairs.json.gz
import { readFileSync } from "node:fs";
import { execSync } from "node:child_process";

const root = process.argv[2];
const { jsonToXml, xmlToJson } = await import(`${root}/lumilang-tools/packages/lumilang-xml/lumilangxml.js`);
const files = execSync("git ls-files 'lumilang/examples/*.lumi.json' 'plugin/plugins/*.lumi.json' 'lumilang/home.lumi.json'",
  { cwd: root }).toString().trim().split("\n");
const pairs = files.map((source) => {
  const xml = jsonToXml(JSON.parse(readFileSync(`${root}/${source}`, "utf8")));
  return { source, xml, json: xmlToJson(xml).json };
});
process.stdout.write(JSON.stringify(pairs));
