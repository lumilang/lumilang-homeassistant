/* The editor edits JSON only: LumiLang XML's parser (a third of the bundle) is left out, and what imports it from the
 * vendored language server is reached only for an XML document. */
const unused = (): never => { throw new Error("LumiLang XML is not edited here"); };
export class XmlError extends Error {}
export const parseXml = unused, toXmlOffset = unused, toJsonOffset = unused, xmlToJson = unused, fenced = unused, xmlSpelling = unused,
  escAttr = unused, escText = unused, classElement = unused, styleText = unused, cssForm = unused, declarations = unused, isObject = unused,
  pairTokens = unused, valueText = unused;
export const SHAPES: never[] = [], TEXT_CONTENT: never[] = [];
