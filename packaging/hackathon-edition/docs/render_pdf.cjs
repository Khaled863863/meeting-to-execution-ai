// Print HOW-TO-USE.html to PDF with headless Chromium. usage: node render_pdf.cjs <in.html> <out.pdf>
const { chromium } = require("playwright");
const path = require("path");
(async () => {
  const b = await chromium.launch(process.env.PW_CHROMIUM_PATH ? { executablePath: process.env.PW_CHROMIUM_PATH } : {});
  const p = await b.newPage();
  await p.goto("file://" + path.resolve(process.argv[2]));
  await p.pdf({ path: process.argv[3], format: "A4", printBackground: true, margin: { top: "14mm", bottom: "14mm", left: "12mm", right: "12mm" } });
  await b.close();
})();
