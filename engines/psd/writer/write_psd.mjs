/**
 * FORMA Studio — Layered PSD Writer (P0, ag-psd)
 *
 * Reads a JSON spec containing raw RGBA layer image buffers (JSON/PNG-decoded by Python)
 * or solid colors, writes a standard layered PSD with flattened composite, and prints
 * a JSON manifest. Never claims native Smart Object support unless verified.
 *
 * Usage:
 *   node engines/psd/writer/write_psd.mjs --spec /path/to/psd_spec.json
 */

import fs from "node:fs";
import path from "node:path";
import { writePsdBuffer } from "ag-psd";

function parseArgs(argv) {
  const idx = argv.indexOf("--spec");
  if (idx === -1 || !argv[idx + 1]) {
    throw new Error("Missing required --spec <path> argument");
  }
  return argv[idx + 1];
}

function loadRawRgba(rawPath, width, height) {
  const buf = fs.readFileSync(rawPath);
  const expected = width * height * 4;
  if (buf.length !== expected) {
    throw new Error(
      `Raw RGBA buffer size mismatch for ${rawPath}: got ${buf.length}, expected ${expected}`
    );
  }
  return {
    width,
    height,
    data: new Uint8ClampedArray(buf.buffer, buf.byteOffset, buf.byteLength),
  };
}

function makeSolidImageData(width, height, rgba) {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < data.length; i += 4) {
    data[i] = rgba[0];
    data[i + 1] = rgba[1];
    data[i + 2] = rgba[2];
    data[i + 3] = rgba[3];
  }
  return { width, height, data };
}

function buildLayer(layerSpec, canvasW, canvasH) {
  const layer = {
    name: layerSpec.name,
    opacity: typeof layerSpec.opacity === "number" ? layerSpec.opacity : 1,
    blendMode: layerSpec.blendMode || "normal",
    hidden: Boolean(layerSpec.hidden),
  };

  if (Array.isArray(layerSpec.children)) {
    layer.opened = true;
    layer.children = layerSpec.children.map((c) => buildLayer(c, canvasW, canvasH));
    return layer;
  }

  const w = layerSpec.width || canvasW;
  const h = layerSpec.height || canvasH;
  layer.left = layerSpec.left || 0;
  layer.top = layerSpec.top || 0;
  layer.right = layer.left + w;
  layer.bottom = layer.top + h;

  if (layerSpec.raw_rgba_path) {
    layer.imageData = loadRawRgba(layerSpec.raw_rgba_path, w, h);
  } else if (Array.isArray(layerSpec.solid_rgba)) {
    layer.imageData = makeSolidImageData(w, h, layerSpec.solid_rgba);
  }

  return layer;
}

function main() {
  const specPath = path.resolve(parseArgs(process.argv));
  const spec = JSON.parse(fs.readFileSync(specPath, "utf-8"));
  const width = Number(spec.width);
  const height = Number(spec.height);

  if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0) {
    throw new Error(`Invalid canvas dimensions: ${width}x${height}`);
  }

  const compositeImageData = spec.composite_raw_rgba_path
    ? loadRawRgba(spec.composite_raw_rgba_path, width, height)
    : makeSolidImageData(width, height, [242, 243, 246, 255]);

  // ag-psd expects children bottom-to-top in array order
  const psd = {
    width,
    height,
    channels: 4,
    bitsPerChannel: 8,
    colorMode: 3, // RGB
    imageData: compositeImageData,
    children: (spec.layers_bottom_to_top || []).map((l) => buildLayer(l, width, height)),
  };

  const outBuffer = writePsdBuffer(psd, { generateThumbnail: false });
  const outPath = path.resolve(spec.output_psd_path);
  fs.mkdirSync(path.dirname(outPath), { recursive: true });
  fs.writeFileSync(outPath, outBuffer);

  const summary = {
    schema_version: 1,
    fidelity_actual: "layered_psd",
    output_psd_path: outPath,
    bytes: outBuffer.length,
    width,
    height,
    layer_count: (spec.layers_bottom_to_top || []).length,
  };
  process.stdout.write(JSON.stringify(summary) + "\n");
}

main();
