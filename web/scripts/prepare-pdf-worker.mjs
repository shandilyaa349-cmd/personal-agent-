// Copy the exact locked local PDF.js worker, never a CDN URL.
import {copyFile,mkdir,cp} from "node:fs/promises";
import {fileURLToPath} from "node:url";
const root=new URL("../",import.meta.url);
const dest=new URL("public/vendor/",root);
await mkdir(fileURLToPath(dest),{recursive:true});
await copyFile(new URL("node_modules/pdfjs-dist/build/pdf.worker.min.mjs",root),new URL("pdf.worker.min.mjs",dest));
await copyFile(new URL("node_modules/pdfjs-dist/LICENSE",root),new URL("pdfjs-LICENSE.txt",dest));
await cp(new URL("node_modules/pdfjs-dist/standard_fonts/",root),new URL("standard_fonts/",dest),{recursive:true});
