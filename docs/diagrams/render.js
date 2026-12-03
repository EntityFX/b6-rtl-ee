// SVG -> PNG (2x) converter for the hand-laid-out diagrams.
// Requires: npm i @resvg/resvg-js
// Usage:    node render.js docs/diagrams
const fs = require("fs");
const path = require("path");
const { Resvg } = require("@resvg/resvg-js");

const dir = process.argv[2] || "docs/diagrams";
for (const f of fs.readdirSync(dir).filter((x) => x.endsWith(".svg"))) {
  const svg = fs.readFileSync(path.join(dir, f), "utf8");
  const m = svg.match(/width="(\d+)"/);
  const w = m ? parseInt(m[1], 10) : 1600;
  const resvg = new Resvg(svg, {
    fitTo: { mode: "width", value: w * 2 },
    background: "#ffffff",
  });
  const png = resvg.render().asPng();
  fs.writeFileSync(path.join(dir, f.replace(/\.svg$/, ".png")), png);
  console.log("png", f);
}
