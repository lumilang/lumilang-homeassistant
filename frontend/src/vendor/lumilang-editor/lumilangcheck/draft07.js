/* json-schema-library's Draft07, the one place it is imported. Plain node sees the package as CommonJS (the class is on `.default`);
 * a bundler (Vite, Rollup) sees its ES module (the class is a named export, and a static `.default` member only draws a warning
 * that it is always undefined). A namespace import with the member named through a constant is right for both. */
import * as jsonSchemaLibrary from "json-schema-library";

const CJS_DEFAULT = "default";
/** The Draft07 class of json-schema-library. */
export const Draft07 = jsonSchemaLibrary.Draft07 || jsonSchemaLibrary[CJS_DEFAULT].Draft07;
