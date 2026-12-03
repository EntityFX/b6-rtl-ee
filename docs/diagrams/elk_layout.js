// ELK layout helper: reads a graph, writes computed positions + orthogonal
// edge sections. Usage: node elk_layout.js input.json output.json
const fs = require("fs");
const ELK = require("elkjs");

const input = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const direction = input.direction || "RIGHT";

const graph = {
  id: "root",
  layoutOptions: {
    "elk.algorithm": "layered",
    "elk.direction": direction,
    "elk.edgeRouting": "ORTHOGONAL",
    "elk.layered.spacing.nodeNodeBetweenLayers": "55",
    "elk.spacing.nodeNode": "38",
    "elk.spacing.edgeNode": "18",
    "elk.spacing.edgeEdge": "12",
    "elk.layered.crossingMinimization.strategy": "LAYER_SWEEP",
    "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
    "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
    "elk.padding": "[top=24,left=24,bottom=24,right=24]",
  },
  children: input.nodes.map((n) => ({
    id: n.id,
    width: n.w,
    height: n.h,
  })),
  edges: input.edges.map((e) => ({
    id: e.id,
    sources: [e.src],
    targets: [e.dst],
    labels: e.label
      ? [{ text: e.label, width: Math.max(20, e.label.length * 6.6 + 8), height: 16 }]
      : [],
  })),
};

new ELK()
  .layout(graph)
  .then((g) => {
    const out = { nodes: {}, edges: {} };
    for (const n of g.children || []) {
      out.nodes[n.id] = { x: n.x, y: n.y, w: n.width, h: n.height };
    }
    for (const e of g.edges || []) {
      out.edges[e.id] = {
        sections: (e.sections || []).map((s) => ({
          start: s.startPoint,
          bends: s.bendPoints || [],
          end: s.endPoint,
        })),
        labels: (e.labels || []).map((l) => ({
          x: l.x, y: l.y, w: l.width, h: l.height, text: l.text,
        })),
      };
    }
    out.width = g.width;
    out.height = g.height;
    fs.writeFileSync(process.argv[3], JSON.stringify(out));
  })
  .catch((err) => {
    console.error(err);
    process.exit(1);
  });
