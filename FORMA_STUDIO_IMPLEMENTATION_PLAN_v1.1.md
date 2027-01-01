# FORMA STUDIO — Implementation Plan

**Local-first AI Creative Production Studio**  
Versi dokumen: 1.1 — Official Blender Lab MCP | Riset referensi: 1 Januari 2027 | Status: rancangan teknis, belum implementasi atau benchmark.  
Target awal: macOS Apple Silicon; Windows/Linux NVIDIA sebagai target lanjutan. Nama FORMA STUDIO bersifat working title.

## 0. Ringkasan keputusan

**Changelog v1.1 (1 Januari 2027):** gunakan [Blender Lab MCP Server](https://projects.blender.org/lab/blender_mcp) sebagai provider utama AI-to-Blender, naikkan integrasi dasar MCP ke P0, pertahankan headless bpy untuk produksi deterministic, dan jadikan MCP komunitas sebagai referensi opsional. Integrasi MCP bawaan harus bekerja tanpa setup manual di Full Offline Edition. Tambahan spesifikasi §7.2, API, packaging, roadmap, acceptance dan security di bawah ini menggantikan pilihan provider v1.0.

Bangun aplikasi web lokal dengan AI vision dan conversational assistant yang sudah terintegrasi dalam satu paket aplikasi. Pengguna mengunggah satu atau beberapa foto, memilih metode rekonstruksi, melihat dan mengoreksi model 3D di browser, membuat scene produk, lalu menghasilkan file Blender, GLB, PNG dan Photoshop mockup editable. Untuk foto bebas, tambahkan photogrammetry serta generative 3D sebagai engine terpisah. Fokus MVP adalah packaging dan produk karena model parametrik dapat memberikan geometri yang bersih dan dapat diedit tanpa GPU khusus.

**Definisi no-install AI:** pengguna tidak perlu memasang Ollama, Python, Node.js, MCP client, CUDA toolkit, atau mengunduh model secara manual. Build dan installer milik FORMA mengemas runtime, model weights dasar, vision projector, aset, dependency dan engine yang kompatibel. Aplikasi yang berjalan sepenuhnya di browser tanpa service lokal tidak dipilih karena Blender, proses native, akses file dan Photoshop UXP membutuhkan host. UI tetap dapat dibuka di Chrome/Safari melalui localhost. Full Offline Edition harus dapat dipasang dari media lokal dan menyelesaikan semua fitur inti tanpa koneksi, termasuk pertama kali dibuka. Compact Edition boleh melakukan download paket yang disetujui pengguna satu kali.

**Pengecualian:** Photoshop proprietary tidak boleh dibundel sembarangan; fitur Photoshop-native membutuhkan Photoshop berlisensi yang sudah terpasang dan plugin/izin yang disetujui pengguna. Tanpa Photoshop, aplikasi tetap menghasilkan layered PSD dan PNG menggunakan engine sendiri, dengan Smart Object asli hanya jika fixture kompatibilitas lulus. Blender dapat dibundel sebagai distribusi terpisah sesuai GPL dan kewajiban source/notice. Model AI generatif berat hanya tersedia jika hardware dan lisensi mengizinkan. Jangan diam-diam beralih ke API cloud.

## 1. Tujuan, ruang lingkup, dan prioritas

### 1.1 Tujuan produk

- Memotong pekerjaan repetitif desainer packaging, branding, mockup creator, 3D product artist dan studio e-commerce.
- Menghasilkan sumber yang dapat diedit, bukan hanya gambar AI.
- Satu project menyimpan foto, model, material, desain label, scene, render, mockup dan riwayat pekerjaan.
- Menjaga kerahasiaan brief dan foto dengan pemrosesan lokal, tanpa akun atau biaya per generasi.
- AI membantu mengambil keputusan; operasi produksi tetap deterministic, dapat dibatalkan, diulang dan diuji.

### 1.2 Feature matrix

| ID | Fitur | Prioritas | Definition of done |
|---|---|---|---|
| F01 | Installer + built-in AI | P0 | Fresh machine, no external runtime, AI chat dan analisis gambar berfungsi offline |
| F02 | Project library & assets | P0 | CRUD, import, versioning, thumbnail, search, backup/export |
| F03 | Single/multi-photo import | P0 | 1–12 guided views; mode scan menerima batch besar dengan batas konfigurasi |
| F04 | AI image analysis | P0 | JSON valid, kategori objek, material, view, keterbatasan dan rekomendasi pipeline |
| F05 | Parametric packaging | P0 | Box, can, bottle, jar, tube; editable meshes, UV, scale, GLB |
| F06 | 3D viewer/editor | P0 | Orbit, transform, material, label, camera, undo/redo |
| F07 | Studio render | P0 | Preset scene, preview, PNG alpha, EXR passes |
| F08 | Layered PSD | P0 | PSD terbuka tanpa error, layers/masks dan composite konsisten |
| F09 | Smart Object PSD | P1 / gate awal | Replace design tanpa kehilangan transform pada fixture yang didukung |
| F10 | Multi-photo scan | P1 | Camera registration, dense mesh, texture, laporan kualitas |
| F11 | Official Blender Lab MCP | P0 dasar / P1 lanjutan | Bundled server + extension; inspeksi, edit via typed tools, checkpoint dan GLB refresh offline; advanced live workflows P1 |
| F12 | Photoshop bridge | P1 | Pairing lokal, template replacement, save copy, progress |
| F13 | Photo-to-mockup | P1 | Mask, 4-point warp, template plane, manual correction |
| F14 | Batch mockup | P1 | Beberapa desain × angle, queue, retry, manifest output |
| F15 | Single-image generative mesh | P2 | Adapter compatible, export dan quality warnings |
| F16 | True multi-view generative mesh | P2 | Menggunakan input view aktual, bukan sekadar membuat view sintetis |
| F17 | Workflow builder | P2 | Typed DAG, presets, cache, run per node |
| F18 | Pouch cloth, kaca kompleks, animation | P2 | Fitur terpisah sesuai fixture dan capability |

P0 = MVP; P1 = production extension; P2 = advanced. Smart Object dan photogrammetry wajib punya proof of concept di fase 0, walaupun release fitur lengkap ada di P1. Jangan menjanjikan model CAD/manufacturing-grade, bentuk tersembunyi akurat, universal retopology, atau perfect PSD untuk semua jenis objek.

### 1.3 Persona & alur utama

1. Packaging designer: foto depan/samping/atas → masukkan tinggi nyata → AI memilih bottle → edit cap/radius → pasang artwork → render → PSD.
2. Mockup creator: model box → 4 kamera → render passes → template Smart Object → batch 10 artwork → paket PSD + preview.
3. Product artist: 40–100 foto overlap → SfM → MVS → texture bake → Blender cleanup → studio render.
4. Designer tanpa Adobe: foto/3D → browser editor → layered PSD, PNG dan project bundle; artwork tetap reusable melalui aplikasi.

## 2. Arsitektur sistem

```mermaid
flowchart TD
  U[Browser UI / Optional Tauri shell] --> API[Local API - FastAPI]
  API --> DB[(SQLite WAL)]
  API --> FS[(Project filesystem)]
  API --> Q[Durable local job queue]
  API --> AG[AI orchestrator]
  AG --> LLM[Bundled llama-server + GGUF + mmproj]
  AG --> TOOLS[Typed tool gateway]
  TOOLS --> Q
  Q --> CV[Vision / CV worker]
  Q --> SFM[COLMAP + optional OpenMVS]
  Q --> GEN[Optional generative 3D worker]
  Q --> BL[Blender headless worker]
  TOOLS --> MCP[Official Blender Lab MCP via restricted adapter]
  MCP --> LIVE[Interactive Blender]
  Q --> PSD[Native PSD writer]
  Q --> BR[Photoshop UXP bridge]
  BR --> PS[Licensed Photoshop]
  CV --> FS
  SFM --> FS
  GEN --> FS
  BL --> FS
  PSD --> FS
  PS --> FS
```

### 2.1 Stack pilihan

| Layer | Pilihan utama | Alasan |
|---|---|---|
| Web UI | React + TypeScript + Vite | Static build, ringan, tidak perlu Node server di runtime |
| UI | Tailwind CSS, Radix primitives, Zustand | Desktop workspace, state editor |
| 3D | Three.js + React Three Fiber | GLB preview, camera/material editor |
| 2D | Canvas/Konva.js | Mask editing, crop, quad handles, artwork placement |
| Desktop launcher | Tauri 2 / native signed launcher | Lifecycle backend, app directories, browser launch |
| API | Python FastAPI + Pydantic | Typed contract untuk vision, jobs dan engines |
| DB | SQLite WAL + SQLAlchemy/Alembic | Local single-user, tanpa Redis/PostgreSQL |
| Queue | SQLite jobs + process supervisor | Restart recovery dan bounded resource usage |
| Local AI | llama.cpp + Qwen3-VL-4B-Instruct GGUF | CPU/Metal, multimodal, no daemon install |
| Vision | OpenCV + ONNX Runtime + rembg (approved weights) | Segmentation, pose cues, matching, image QC |
| Reconstruction | COLMAP + optional OpenMVS | SfM, densify, mesh, texture |
| Geometry | Blender bpy + Open3D (optional) | Clean, decimate, bake, editable scene |
| Interactive 3D agent | Blender Lab MCP server + extension + restricted MCP client | Built-in AI, scene inspection and controlled live edits offline |
| PSD | ag-psd + psd-tools validator | Writer dan independent inspection |
| Photoshop | Custom UXP plugin + local RPC | Native Smart Object operations |
| Tests | pytest, Vitest, Playwright, golden fixtures | Unit, integration, end-to-end |

Node hanya diperlukan untuk build frontend dan PSD sidecar apabila ag-psd tidak berjalan di web worker. Jika menggunakan sidecar, bundel Node runtime dan JS bundle; tidak ada npm install untuk pengguna. Pin versi setelah spike; jangan menggunakan latest floating di production.

### 2.2 Process boundaries

- Launcher menjalankan backend di `127.0.0.1` pada port dinamis, memilih port kosong, membuka browser ke URL lokal, menyimpan PID dan menyediakan tray/quit. Backend menyajikan static build frontend pada origin yang sama. Tidak ada host `0.0.0.0` secara default.
- AI server hanya private loopback; supervisor start/stop sesuai kebutuhan, health check, idle unload dan crash recovery. Browser tidak mengakses model server langsung.
- Blender production menjalankan proses headless dengan script yang telah ditandatangani/pinned. Blender Lab MCP digunakan untuk inspeksi dan live edit AI, bukan syarat render batch. Server MCP dan extension dibundel dan diprovision otomatis pada profil Blender milik FORMA.
- Worker AI/CV/SfM/MVS/Blender/PSD memiliki workspace terisolasi, timeout, cancellation, logging terstruktur dan resource budget. GPU/Metal heavy task dieksekusi serial secara default.
- Photoshop bridge di dalam host Adobe melakukan polling job yang sudah disetujui, tidak diasumsikan dapat berjalan ketika Photoshop ditutup. Save As copy, bukan overwrite dokumen aktif.
- Semua intermediate besar ditulis ke disk; hanya ID/path yang sudah divalidasi dan metadata dikirim melalui API.

### 2.3 State dan sumber kebenaran

SQLite menyimpan metadata dan job state; file asli immutable; `scene.json` dan `.blend` versioned. Browser adalah editor untuk parameter supported, bukan reimplementasi seluruh Blender. Browser preview memakai GLB; final Blender render merupakan sumber kebenaran pencahayaan. Perubahan live Blender harus disimpan sebagai revision dan di-export ulang agar browser sinkron; jika revision bentrok, tampilkan conflict dan fork.

## 3. Built-in AI: tanpa instalasi manual

### 3.1 Model dan runtime

Default candidate: Qwen3-VL-4B-Instruct quantized Q4_K_M + projector `mmproj` yang berasal dari checkpoint/format yang kompatibel; pilih dan pin file aktual melalui build manifest, bukan menebak nama file. Model card resmi GGUF menyebut kompatibilitas llama.cpp dan Metal. Untuk hardware 8 GB, evaluasi model 2B atau text-only fallback dengan CV deterministic. Untuk 24–32 GB, 8B dapat dipertimbangkan setelah benchmark. VLM bukan engine pembuatan 3D: ia menganalisis, membuat rencana dan memilih tool.

Paket dasar mencakup:

- binary `llama-server` serta library/Metal resources yang dibutuhkan;
- GGUF weights + mmproj + tokenizer/chat template yang cocok;
- model segmentation ringan dengan lisensi redistribusi disetujui;
- Python runtime per OS/arch dan frozen backend/worker dependencies;
- Blender binary, addon, native libs dan preset scene bila release manifest menyatakan bundled;
- frontend, font/icon lokal berlisensi, HDRI/texture lokal yang boleh didistribusikan, template PSD legal;
- file LICENSE, NOTICE, SBOM, source offer/archive sesuai kewajiban tiap komponen.

Contoh kontrak start runtime (developer-facing; opsi disesuaikan dengan build terpin):

```bash
./runtime/llama-server --model ./models/assistant/model.gguf \
  --mmproj ./models/assistant/mmproj.gguf --host 127.0.0.1 \
  --port 17861 --ctx-size 4096
```

Port contoh bukan hardcoded production. Supervisor menentukan context, batch size, GPU offload sesuai RAM. Jangan memakai parameter `-hf` pada runtime offline karena berpotensi download. Model server hanya menerima request internal yang tervalidasi, tidak dibuka ke LAN.

### 3.2 Dua jenis installer

| Paket | Isi | Koneksi |
|---|---|---|
| Full Offline | Core + model assistant/vision + Blender + runtime + preset | Tidak diperlukan untuk fitur inti, termasuk first run |
| Compact | Core launcher + UI + downloader internal | Internet satu kali untuk model pack; setelah verified dapat offline |
| Advanced packs | Optional scan, 3D generative, model assistant lebih besar | Import file `.formapack` offline atau download eksplisit |

Distribusi macOS `.dmg` signed/notarized; app bundle immutable, model data besar bisa dipindah ke Application Support atau lokasi eksternal oleh wizard, dengan hash validation. Model pack bukan executable arbitrary plugin. Gunakan signed manifest, SHA-256, resume download, atomic staging/rename, rollback, dan periksa ruang disk sebelum unpack. Update manual offline menggunakan file bundle; online update opt-in. Tidak ada model download terselubung pada mode offline.

### 3.3 First-run UX

1. Buka aplikasi → launcher memulai API → browser otomatis terbuka.
2. Hardware diagnostics: OS, arch, RAM, free disk, Metal/CUDA backend, Blender executable, Photoshop availability.
3. Verify models, dependencies dan license manifest. Tidak perlu akun atau terminal.
4. Jalankan smoke inference dari fixture lokal; tampilkan ready/fallback per engine.
5. Pilih workspace folder dengan dialog OS; jangan scan seluruh komputer.
6. Tampilkan project contoh dan tombol New Project.
7. Photoshop pairing hanya ketika user memilih Photoshop-native; tampilkan instruksi plugin `.ccx` resmi dan approval.

### 3.4 AI assistant di website

Sidebar/command palette menerima teks Indonesia/Inggris dan gambar yang user pilih. Fitur: classify object, view label, rekomendasi dimensi (bukan pengukuran pasti), detect printed artwork, suggest material, suggest lighting, generate edit plan, inspect render, explain errors, create mockup variants, dan project-aware Q&A. Chat streaming SSE, stop button, regenerate, riwayat per project dan clear history. Local context retrieval dari metadata project via SQLite FTS; tidak perlu vector DB pada MVP.

AI menjalankan pola `observe → propose → validate → approve (jika berisiko) → execute → verify → summarize`. Jangan memberikan akses filesystem bebas, shell, unrestricted Python atau internet. Tool call dari LLM harus dianggap data tidak tepercaya; schema validated, scope project dan budget enforced. Jalankan tool deterministik, bukan mengandalkan jawaban AI sebagai bukti berhasil.

Contoh schema rencana:

```json
{
  "intent": "create_packaging_model",
  "project_id": "prj_001",
  "category": "bottle",
  "views": [{"asset_id":"img_01","role":"front"}],
  "dimensions": {"height_mm": 180, "diameter_mm": 65, "source":"user_measurement"},
  "material": "matte_plastic",
  "uncertainties": ["back label not observed"],
  "steps": [{"tool":"model.create_parametric","args":{"preset":"bottle"}}],
  "requires_confirmation": false
}
```

Schema `extra=forbid`, enum allowlist, positive bounded dimensions, asset belongs to project, per-tool required parameters. Confidence dari VLM hanya heuristic, bukan probabilitas terkalibrasi. Jika invalid: retry satu kali dengan validation feedback, lalu UI form/manual fallback. Maksimum 8 tool calls per plan awal; long job diserahkan ke queue. Prompt injection pada OCR/foto/brief tidak boleh mengubah policy, akses path atau koneksi jaringan.

### 3.5 Model/engine registry

```json
{
  "id": "assistant-qwen3vl-4b-q4",
  "kind": "vision_language",
  "revision": "PIN_AT_RELEASE",
  "runtime": "llama.cpp",
  "platforms": ["darwin-arm64", "win-x64", "linux-x64"],
  "files": [{"path":"model.gguf","sha256":"BUILD_GENERATED"}, {"path":"mmproj.gguf","sha256":"BUILD_GENERATED"}],
  "license": "Apache-2.0",
  "requires_network_at_runtime": false,
  "min_ram_mb": null,
  "status": "candidate"
}
```

Nilai hash, ukuran, minimum RAM dan revision wajib diisi dari artefak yang benar-benar diuji sebelum release. Status lifecycle: missing → verifying → ready / incompatible / corrupt / blocked_license. Registry memberi capability untuk UI, bukan hanya toggle kosmetik.

## 4. Image intake dan photo capture guidance

### 4.1 Input

JPG/JPEG, PNG, WebP, TIFF dan HEIC bila decoder terbundel; foto original immutable. Artwork PNG/SVG/PDF rasterized pada DPI eksplisit; file Illustrator/PSD impor melalui adapter teruji. Tolak file rusak, decompression bomb, path traversal, archive symlink dan SVG external references/scripts. Batas awal: 50 MB per foto, 100 foto per scan (configurable), 30 MP decode limit, thumbnail 512 px; ubah sesuai benchmark.

### 4.2 Guided product capture

- 1 foto: silhouette + VLM + preset; model bagian belakang diperkirakan.
- 3–8 foto: front/back/left/right/top dan 3/4. Ideal untuk parametric fitting, bukan jaminan photogrammetry padat.
- 30–100+ foto: scan dengan overlap sekitar 60–80%, 2–3 ring ketinggian, objek rigid, exposure stabil, fokus tajam. Tambah view atas/bawah bila aman. Jumlah hanya panduan; kualitas dan coverage lebih penting.
- Masukkan satu dimensi nyata atau scale marker untuk absolute scale. EXIF focal length membantu, bukan pengganti calibration.
- Kaca, chrome, kain bergerak dan permukaan polos membutuhkan pendekatan khusus; tawarkan procedural fallback. Untuk turntable, gunakan mask/crop dan metode object-centric agar background statis tidak mendominasi feature matching.

### 4.3 Preprocessing pipeline

1. Copy original, SHA-256 dedup, MIME sniff, EXIF normalize orientation dan color profile.
2. Buat thumbnail, image pyramid, simpan camera metadata yang relevan; strip GPS dari export default.
3. Quality checks: blur via Laplacian variance (threshold kalibrasi fixture), exposure histogram, duplicate/near duplicate, resolution, coverage estimate.
4. Segmentasi produk melalui rembg atau manual polygon; SAM2 optional untuk refinement. Simpan soft alpha dan binary mask, bukan overwrite foto.
5. View tagging dari AI dengan user correction. Deteksi foto campur objek berbeda dan warning.
6. Generate silhouette contours, keypoints, crop transform, normalized analysis images; geometry pipeline mempertahankan intrinsics/crop mapping.
7. Return `PhotoAnalysis` dengan per-image quality, role, mask ID, camera hint, dimension anchor, recommendations. Jangan menghalangi pekerjaan hanya karena satu foto blur; exclude/retake option.

## 5. Reconstruction engine: empat mode

### 5.1 Mode A — Procedural/parametric (MVP default)

Untuk produk simetris/packaging. AI mengklasifikasi objek; CV mengukur silhouette; optimizer menyesuaikan parameter; Blender membuat model.

| Preset | Parameter minimum |
|---|---|
| Box | width, height, depth, corner radius, flap seam, label faces |
| Can | radius, height, top/bottom bevel, rim, lid/pull-tab preset |
| Bottle | body height, width/depth, shoulder profile, neck, cap type, label band |
| Jar | radius, body height, wall/cap height, lip, label band |
| Tube | width/depth, taper, length, crimp, cap |
| Pouch (P2) | width, height, gusset, seal, bulge, wrinkle seed |

Algorithm:

- Pilih generator dari kategori atau override user. Blender unit meter; input UI mm, conversion explicit.
- Silhouette profil lathe untuk bottle/can/jar; box/tube pakai mesh/curve/extrude dan bevel. Bagian body/cap/label/insert dipisah dengan stable semantic IDs.
- Dari front/side/top views, fit scale, aspect ratio, radius/profile dengan optimizer robust. Bila kamera belum calibrated, jangan menganggap orthographic; tawarkan manual alignment dan tampilkan ukuran sebagai estimated.
- Objective candidate: weighted silhouette IoU loss + normalized landmark distance + parameter prior; jika kamera diperkirakan, joint optimization pose dan shape dengan bounds. Fit per-view, beri error overlay, reject inconsistent view.
- Generate UV deterministic: cylinder seam di belakang, front/back faces mapped terpisah, padding atlas; label plane/mesh terpisah bila perlu. Assign PBR materials default, modifier stack non-destructive.
- Export `.blend`, `.glb` dan JSON params; optional OBJ/STL sesuai capability. GLB dapat mempertahankan sebagian material, bukan modifier procedural; BLEND tetap master.
- Manual editing: dimension fields, sliders, profile points, cap dropdown, mirror, add/remove component, before/after overlays dan undo/redo.

Acceptance awal: 5 preset × minimal 3 ukuran, geometry valid, UV konsisten, tidak ada NaN, tidak ada missing textures, bbox sesuai parameter, visible comparison masuk akal. Target silhouette IoU median ≥0.90 pada fixture orthographic matte yang telah didefinisikan; target bukan jaminan pada foto bebas.

### 5.2 Mode B — Photogrammetry / Scan (P1)

Untuk objek nyata dengan detail permukaan, terutama yang cukup bertekstur.

```mermaid
flowchart LR
  A[Photos + masks] --> B[Feature extraction / matching]
  B --> C[COLMAP SfM / camera poses]
  C --> D{Registration quality}
  D -->|Pass| E[Undistort / export cameras]
  D -->|Low| F[Retake / remove bad views / parametric fallback]
  E --> G[Dense MVS]
  G --> H[Mesh + refine + texture]
  H --> I[Blender cleanup / scale / UV]
  I --> J[GLB + BLEND + QC report]
```

- COLMAP feature extraction/matching pada CPU untuk Mac; sequential matching untuk ordered captures atau exhaustive untuk set kecil; mapping menghasilkan sparse cloud dan camera poses. Gunakan flags yang sesuai versi CLI terpin, bukan menyalin command versi lama.
- Simpan `database.db`, sparse models, selected model, cameras/images/points; ukur registered ratio, reprojection error, track length dan disconnected components. Candidate gate: ≥80% view registered dan median reprojection ≤2 px pada fixture terkontrol; jika gagal tawarkan retake atau rerun dengan settings.
- Dense stage: COLMAP dense resmi membutuhkan GPU backend yang didukung dan jangan mengasumsikan Apple Metal didukung. Gunakan OpenMVS adapter (uji binary arm64, CPU/Metal capability per release), setelah export undistorted images/cameras melalui format yang cocok. Lisensi AGPL wajib direview sebelum bundling. Jika tidak tersedia, hanya label sparse preview atau gunakan procedural; jangan menyebut sparse point cloud sebagai final mesh.
- OpenMVS pipeline concept: InterfaceCOLMAP → DensifyPointCloud → ReconstructMesh → RefineMesh (optional) → TextureMesh. Pin actual CLI flags, validate coordinate transforms, textures dan camera mapping. Per-job workdir, subprocess argv tanpa shell.
- Cleanup: remove small components berdasarkan user review, preserve silhouette, optional voxel remesh/decimation, normals, UV/texture bake, manual crop of floor/background. Scale dari known measurement; tanpa anchor = relative units.
- Simpan high-poly master, decimated preview 50k–150k triangles target, texture atlas 2K/4K, camera poses, QC overlays. Rekonstruksi scan bukan CAD dan bagian occluded bisa kosong.

### 5.3 Mode C — AI reconstruction (P2 optional)

- TripoSR: candidate single image. Jangan memberinya beberapa foto dan mengklaim true multi-view. Jika dipakai sebagai fallback, pilih foto terbaik dan tandai model speculative. CUDA/native extension dan CPU speed perlu diuji di Mac.
- Hunyuan3D-2mv: candidate true multi-view shape model dengan named view mapping sesuai dokumentasi, bukan set foto acak. Hunyuan license model khusus perlu legal review; default tidak dibundel sampai persetujuan. Checkpoint shape dan paint terpisah.
- TRELLIS.2: candidate high-quality single image/PBR untuk Linux NVIDIA. Upstream mencatat Linux, ≥24 GB VRAM dan CUDA; jangan aktifkan pada Mac hanya karena unified RAM besar. Port komunitas adalah experimental adapter terpisah.
- Output semua model normalized menjadi mesh + materials + source provenance. Limit resolution dan poly count; optional cleanup tidak mengklaim quad topology sempurna.
- Weights dan runtime per engine isolated; offline inference dari local path; tidak ada auto download saat job. Capability gating berdasarkan platform, backend, available memory dan license.

### 5.4 Mode D — Hybrid (MVP assisted, P1 advanced)

VLM mengenali kelas dan view; optimizer procedural fit dari beberapa foto; foto dapat diproyeksikan menjadi texture atau referensi label; bila scan tersedia, gunakan scan sebagai reference shape dan fit preset terhadap point cloud/mesh. Model generatif hanya digunakan bila preset tidak cocok dan engine available. Jangan menggabungkan koordinat mesh antar foto secara naif.

Auto routing:

| Input | Engine yang direkomendasikan |
|---|---|
| 1–8 foto, packaging | Parametric/hybrid |
| 30+ foto overlap, benda textured | Photogrammetry jika tersedia |
| 1 foto objek organik | Single-image AI jika supported |
| Named multi-view objek bebas | Multi-view AI jika supported/license clear |
| Reflektif/transparan | Parametric/manual material |
| Tidak cukup informasi | Request missing views/measurement atau approximate preview |

User selalu dapat override engine yang ready. UI tampilkan alasan, perkiraan resource dan quality limitations sebelum submit.

## 6. Texture, artwork dan material pipeline

- Material schema: baseColor (sRGB), roughness, metallic, normal, transmission, IOR, alpha mode, texture IDs, UV mapping. Blender shader dan glTF PBR approximation dipetakan; unsupported nodes dibake atau diberi warning.
- Artwork dari user file diprioritaskan dibanding AI-generated label; preserve typography, logo dan aspect ratio. OCR hanya membantu identifikasi, tidak merekonstruksi logo secara otomatis.
- Photo projection: camera calibration → project mesh triangles → visibility/occlusion test → view-angle weighting → color compensation → seam blend → atlas. Jangan bake shadow/reflection menjadi albedo tanpa warning; material extraction dari foto tunggal underdetermined.
- Artwork label UV: cylindrical label wraps via UV band, planar faces homography, user controls width/height/offset/rotation, repeat/mirror, safe area dan bleed. Simpan artwork original dan derived raster.
- Texture packs lokal; allow import user textures; jangan menyertakan HDRI/asset tanpa hak distribusi. Color workflow: linear EXR intermediate, sRGB preview dan output ICC profile; tangani alpha premultiplied/straight konsisten.

## 7. Blender integration dan rendering

### 7.1 Headless worker (default)

Contoh developer command:

```bash
blender --background --factory-startup --disable-autoexec --python-exit-code 1 \
  --python ./engines/blender/scripts/run_job.py -- --spec ./jobs/job-id/spec.json
```

Gunakan executable path yang diverifikasi, arg array dan process group; jangan menerima script path dari AI. `run_job.py` membaca typed spec,membuat scene dari library, export dan tulis result JSON. Blender Python environment dipisahkan dari backend Python. Disable auto execution ketika membuka .blend tak terpercaya; tetap perlakukan file kompleks sebagai input berisiko dan gunakan isolation.

Tool API minimal:

| Tool | Args / result |
|---|---|
| model.create_parametric | preset, dims, material → revision ID |
| model.import_mesh | asset ID, units → revision ID |
| model.apply_artwork | mesh semantic ID, artwork ID, UV params → revision |
| model.inspect | revision → bbox, topology metrics, material IDs |
| model.cleanup | revision, bounded settings → new revision |
| scene.create | model revision, preset, background → scene ID |
| scene.set_camera | scene ID, focal length, target, pose → revision |
| scene.set_lighting | scene ID, preset/intensity/temperature → revision |
| render.preview | scene ID, camera ID, size → PNG |
| render.final | scene ID, cameras, passes, resolution → job ID |
| export.model | revision, format → artifact IDs |

### 7.2 Official Blender Lab MCP (P0 core, P1 advanced)

**Provider utama:** [Blender Lab MCP Server](https://www.blender.org/lab/mcp-server/), repository kanonis [lab/blender_mcp](https://projects.blender.org/lab/blender_mcp), bukan repository GitHub komunitas. Ini proyek Blender Lab; jangan menyamakannya dengan jaminan dukungan production/LTS. [Manifest upstream](https://projects.blender.org/lab/blender_mcp/src/branch/main/mcp/manifest.json) menyatakan GPL-3.0-or-later. [Tag v1.0.2](https://projects.blender.org/lab/blender_mcp/src/tag/v1.0.2) terindeks dan dapat dijadikan kandidat evaluasi, bukan klaim rilis terbaru. Pin commit/tag server dan extension yang kompatibel setelah pengujian. Halaman utama saat riset tidak dapat dibuka penuh melalui web tool; informasi upstream berdasarkan hasil indeks dokumentasi, repository dan manifest. Audit source/release langsung sebelum build.

Upstream terdiri atas server MCP subprocess (stdio) dan extension di Blender yang menerima perintah melalui TCP. FORMA menjadi MCP host/client dan embedded local LLM tetap menjadi planner. MCP mengontrol Blender; bukan model AI rekonstruksi mesh. MCP dapat membaca/menjelajahi scene dan membantu eksekusi operasi Blender, termasuk melalui Python. Dokumentasi upstream memperingatkan bahwa kode buatan LLM dapat dieksekusi tanpa guard bawaan. Karena itu jangan mengekspos raw server kepada AI atau browser.

```mermaid
flowchart LR
  UI[Browser AI chat and 3D editor] --> AG[Local AI / llama.cpp]
  AG --> PLAN[Schema validator and approval]
  PLAN --> GW[FORMA restricted MCP host]
  GW -->|MCP stdio| SERVER[Blender Lab MCP subprocess]
  SERVER -->|Private TCP| ADDON[Blender Lab extension]
  ADDON --> BP[Managed Blender session / bpy]
  PLAN --> JOB[Deterministic headless bpy jobs]
  BP --> REV[Versioned BLEND and GLB]
  JOB --> REV
  REV --> UI
```

#### 7.2.1 Distribution dan first-run tanpa setup manual

- Build pipeline mengambil source official yang dipin; siapkan wheel/package server dan semua dependency offline, extension ZIP versi cocok, dokumentasi yang dibundel upstream, serta Blender executable yang kompatibel. Catat SHA256, SPDX, commit, build target, SBOM, dan source/notice GPL untuk distribusi serta perubahan lokal. Review kewajiban lisensi integrasi; isolasi proses bukan jaminan compliance.
- Full Offline Edition mengemas semuanya dalam installer; tidak menjalankan pip, uvx, git clone, download extension atau fetch docs saat first-run. Compact Edition hanya menggunakan download berizin sebagaimana §3.2.
- Launcher menyiapkan profil Blender khusus FORMA (config/scripts/extensions terisolasi), install/enable extension melalui mekanisme Blender yang didukung versi pin, lalu jalankan managed Blender. Jangan mengubah preferensi Blender milik user tanpa approval. Bila versi belum memiliki provisioning headless yang teruji, lakukan spike dan gate release, bukan meminta user menyiapkan MCP sendiri.
- Backend spawn MCP subprocess dengan executable path tetap, environment minimal, stdin/stdout untuk protokol dan stderr untuk log. Gunakan MCP SDK client yang dipin; initialize, negotiate capabilities, list tools/resources, validasi schema, dan map tool yang telah diaudit. Jangan mengasumsikan nama tool upstream tetap sama.
- Gunakan TCP private loopback dengan isolasi OS yang tervalidasi. Token dan handshake FORMA adalah lapisan wrapper sendiri, bukan klaim autentikasi native upstream. Jika upstream tidak memiliki kontrol akses yang cukup, patch server/extension atau isolasi channel OS sebelum enable. Jangan membuka port LAN, expose raw TCP, atau percaya bahwa localhost sendiri aman.
- Health states: `not_started`, `starting`, `ready`, `busy`, `degraded`, `disconnected`, `incompatible`, `blocked_security`. Server/extension failure tidak menghentikan parametric modeling via headless worker.
- Pilihan Open in Blender menggunakan salinan/revision project; optional external Blender pairing hanya setelah izin dan verifikasi versi. Session ID harus terikat ke instance dan project, bukan active Blender secara global.

#### 7.2.2 Typed tool gateway

Nama berikut adalah **API internal FORMA**, bukan nama tool official upstream. Adapter memetakan ke tool resmi yang diaudit atau script bpy tetap milik FORMA. Jangan meneruskan arbitrary Python dari LLM. Parameter enum/range, asset ID dan scene revision wajib tervalidasi; tool hasil discovery tidak otomatis terekspos ke AI.

| Internal tool | Input / output | Eksekusi dan izin |
|---|---|---|
| `blender.inspect_scene` | session ID → objects, materials, camera, revision | Read-only, MCP |
| `blender.inspect_object` | object ID → bbox, transforms, topology | Read-only, MCP / fixed query |
| `blender.create_product` | preset, dims, material → revision | Fixed bpy template, MCP managed session atau headless |
| `blender.import_reconstruction` | validated asset ID → object IDs | Fixed script, only workspace |
| `blender.edit_geometry` | object ID, bounded modifier/transform → revision | Approve plan, checkpoint |
| `blender.apply_artwork` | artwork ID, semantic surface ID, UV params | Fixed script, checkpoint |
| `blender.set_material` | material preset, bounded values | Fixed script, checkpoint |
| `blender.set_studio` | camera/light presets, bounded values | Fixed script, checkpoint |
| `blender.preview` | scene revision, camera ID → thumbnail | MCP supported render or headless preview |
| `blender.commit_revision` | session, expected revision → BLEND/GLB IDs | Atomic save copy, validation, conflict detection |
| `blender.render_final` | revision, cameras, passes → job ID | Headless worker only by default |

Default-deny raw code execution, shell, unrestricted import/export paths, network requests, external plugins, arbitrary documentation URLs dan file deletion. Untuk operasi yang tidak ada tool typed, AI menjelaskan batasan atau meminta input; jangan bypass dengan generated code. Bila wrapper perlu memanggil tool eksekusi upstream, hanya script template yang dikontrol developer dengan argumen data terserialisasi dan terverifikasi yang boleh dikirim; tidak ada source code bebas dari LLM. Raw execution tetap tidak tersedia sebagai fitur default. Isolasi proses/file/network dan threat-model juga mencakup koneksi langsung ke addon, bukan gateway saja.

#### 7.2.3 Image/multi-photo to 3D via MCP

1. User memilih `AI Blender MCP` pada halaman Reconstruct dan mengunggah 1–12 reference views; AI lokal mendeteksi kategori, peran view, bentuk, material, missing information dan scale anchor.
2. Vision worker menyusun silhouette/contour, estimated proportions, confidence dan candidate preset. Untuk scan bebas, COLMAP/MVS atau generative adapter menghasilkan mesh terlebih dahulu; jangan mengklaim MCP menggantikan reconstruction engine.
3. AI menyusun typed plan (create body/cap, bevel, UV, material) dan preview perubahan. User dapat approve atau koreksi dimensi. Orchestrator menjalankan operasi terverifikasi berurutan lewat gateway.
4. Blender melakukan modeling/cleanup, inspeksi mesh, material, UV dan checkpoint. Untuk guided mode, render preview tiap view dan bandingkan silhouette referensi; lakukan bounded refinement (mis. maksimal 3 iterasi, configurable), lalu tampilkan selisih dan confidence, bukan jaminan akurasi.
5. Commit versioned `.blend`, export `.glb`, refresh browser viewport, tampilkan report. User bisa melanjutkan chat: “buat tutup lebih pendek”, “ubah material jadi matte”, “render tiga sudut”. Perubahan selalu berbasis revision terbaru.
6. Final render dan PSD menggunakan pipeline §7.3–8; simpan provenance metode reconstruction dan operasi MCP.

#### 7.2.4 Lifecycle, recovery dan observability

- Satu mutation aktif per managed Blender session; lock per project; request ID, expected revision, timeout dan cancellation. Jangan retry mutation secara buta setelah timeout: inspect state, rollback checkpoint atau resume dengan idempotency.
- Sebelum perubahan geometry/scene, simpan checkpoint di project. Commit baru hanya setelah validasi `.blend`/GLB; artifact partial tidak boleh menggantikan revision aktif. Browser reload preview dari revision baru.
- Bila server crash, stop orphan process, reconnect dengan bounded backoff, re-discover schema, verifikasi session/revision. Jika tidak dapat dipastikan, mark failed dan tawarkan reopen checkpoint. Background worker tetap dapat dipakai. Upstream background mode memiliki batasan deferred responses; jangan menganggap semua interactive tools bekerja headless.
- Simpan tool name internal, schema version, input yang sudah disanitasi, duration, revision before/after, error code dan local logs. Jangan merekam foto/prompt penuh dalam diagnostic export tanpa izin.
- Tambah tests: fresh install offline, initialize/list tools, inspect known scene, create/edit model dan export, process restart, schema drift, unauthorized direct socket access, blocked arbitrary code, multi-instance isolation, revision conflict, no network egress. Tool availability harus berdasarkan hasil discovery dan health check, bukan status palsu.

#### 7.2.5 Provider alternatif

[ahujasid/mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) adalah proyek komunitas independen, bukan Blender Foundation. Simpan sebagai referensi pola integrasi atau adapter alternatif opt-in setelah audit lisensi, cloud tools dan telemetry. Jangan bundel dua provider aktif default. FORMA harus dapat menggunakan headless bpy jika MCP official tidak tersedia. Popularitas GitHub bukan alasan mengganti provider kanonis.

### 7.3 Scene & render

Preset: white seamless, studio softbox, premium pedestal, flat lay, dramatic rim, transparent product background, simple brand palette. Kamera front/side/3-4/top/custom; orthographic vs perspective; auto frame berdasarkan bbox. Render preview 512–1024 px Eevee atau backend tested; final 2K/4K Cycles CPU/Metal jika tersedia. Pilih device dengan query Blender capability, bukan asumsi semua Mac mendukung semua GPU features. Cancellation stop process dan preserve latest valid checkpoint.

Render bundle per camera:

- `beauty.png`, `beauty.exr`, `object_mask.png`, `label_mask.png`, `base_color.exr`, `shadow.exr`, `diffuse_direct/indirect.exr`, `glossy/specular.exr`, `normal.exr`, `depth.exr`, `uv.exr` (custom UV AOV if needed), Cryptomatte IDs dan metadata.
- Render clean plate/background, neutral label dan label test grid. Tidak semua pass tersedia di semua engine; validate pass list dan fail clearly jika mandatory pass tidak ada.
- Shadow catcher/reflection interaction di Cycles mungkin memerlukan compositing/scene variant. Jangan sekadar menumpuk semua pass dalam Photoshop dan mengklaim hasil physically exact. Store composition recipe dan compare beauty.
- Save camera transform, lens, resolution, color management, scene seed, source revision dan exact engine version untuk reproducibility.

## 8. Photoshop mockup engine

### 8.1 Tiga jalur output yang berbeda

| Mode | Output | Syarat |
|---|---|---|
| Native Layered PSD | Background, object, artwork raster layer, masks, shadow/highlight dan composite | Tanpa Photoshop; ag-psd writer dan validator |
| Native Smart Object PSD | Embedded artwork Smart Object, transform/warp, editable layers | Photoshop UXP atau writer yang terbukti round-trip pada fixture tertentu |
| Dynamic 3D Mockup | Artwork source + UV mapping + render ulang + PSD/PNG export | Blender; kualitas paling baik pada kaca/cylinder/reflection |

Jangan menamai raster layer sebagai Smart Object. UI output label `Layered PSD`, `Verified Smart Object PSD`, atau `Dynamic mockup / rerender required` sesuai capability dan hasil validasi.

### 8.2 Existing template → batch

User import template legal, inspect Smart Object ID/slot names, map artwork to slots, optional color/background changes, render previews. Photoshop-native path membuka salinan template, mengganti contents embedded/linked sesuai mapping, commit/save copy, close hanya dokumen yang dibuat job. Template parser independent untuk preflight; PSD unknown effects tidak diubah secara buta oleh writer. Fail per-file tanpa menimpa template.

### 8.3 Blank photo → mockup

1. Segment surface/product dan pilih planar/cylinder/cloth. VLM propose quadrilateral, user correction wajib bila confidence rendah.
2. Planar: compute perspective homography dari empat titik berurutan, reject self-intersection/degenerate quad; anti-aliased mask, occlusion mask.
3. Estimate shading/highlights dengan teknik CV atau neutral source; preserve texture, clamp warna. Dari foto saja, albedo dan lighting tidak uniquely recoverable, sehingga hasil approximate.
4. Cylinder: warp grid/UV projection dari model proxy; Photoshop warp approximation diuji. Cloth/displacement P2; jangan menjanjikan exact mapping.
5. Layer composition, preview, export; user bisa brush mask, edit vertices, adjust opacity, multiply/screen dan displacement strength.

### 8.4 3D render → PSD

Buat output dari render passes dan artwork mapping. Contoh struktur top-to-bottom:

```text
Product_Mockup.psd
├── 90_COLOR_ADJUSTMENTS (optional; native tested)
├── 80_HIGHLIGHTS_REFLECTIONS
├── 70_SURFACE_TEXTURE
├── 60_PRODUCT [group]
│   ├── YOUR_DESIGN_HERE [embedded Smart Object only if verified]
│   ├── Artwork clip/mask
│   ├── Product shading
│   └── Product base
├── 40_CONTACT_SHADOW
├── 30_AMBIENT_SHADOW
└── 10_BACKGROUND [image / solid]
```

Planar face mapping: project world-space corners dengan camera matrix ke pixel; convert to PSD quad with correct orientation. Cylinder: projected UV map untuk raster preview; untuk native PSD gunakan approved warp/displacement representation hanya jika editable replacement lulus. Reflection yang bergantung pada artwork memerlukan rerender Blender; simpan `mockup_recipe.json` dengan scene ID, slot UV, material state, passes dan camera. Embedded artwork tidak boleh merujuk temporary file yang hilang.

### 8.5 UXP bridge detail

Custom UXP panel `.ccx`, manifest permissions minimal (network loopback origin/port yang didukung oleh manifest dan filesystem scopes), explicit pairing token yang ditampilkan FORMA. Photoshop plugin menerima operation allowlist `inspect_template`, `replace_artwork`, `create_layer`, `create_mask`, `save_copy`, `render_preview`; tidak menerima arbitrary JavaScript. Gunakan `executeAsModal` untuk operasi mutasi, `batchPlay` descriptors yang direkam/diuji pada versi Photoshop target, file tokens melalui UXP filesystem API. Polling/active panel lifecycle diuji; jangan asumsikan background daemon Adobe.

Protocol: plugin hello (version, capabilities, token) → claim job (lease) → execute in modal scope → progress → upload result metadata → ack; cancellation harus mengembalikan status yang benar, cleanup temporary docs dan preserve original. Jika plugin offline/host busy, queue `blocked` dengan actionable UI. Photoshop subscription/activation merupakan external dependency; Adobe punya grace period offline sesuai plan, tidak permanen. Full Offline core tidak bergantung Adobe.

### 8.6 Validasi PSD (release-critical)

- Fixture planar 2K, curved label 2K, multi-face box, transparency, mask clipping dan batch.
- Parse ulang dengan psd-tools/ag-psd, assert dimensions, layer names/order/count, composite exists, embedded data bila Smart Object.
- Buka di Photoshop target yang berlisensi, tidak ada error/repair dialog. Replace design merah → biru via Smart Object, save, reopen, compare transform, mask dan posisi. Uji file dipindah komputer/path lain untuk embedded object.
- Target preview composite SSIM ≥0.98 pada fixture planar yang dikontrol; cek edge halos, alpha, color profile dan text sharpness. Threshold ini target engineering, bukan benchmark.
- Jika gagal, fallback layered PSD dan recipe. ag-psd punya keterbatasan redraw dan PSD feature support; psd-tools digunakan sebagai validator, bukan jaminan Photoshop-native fidelity.

## 9. Web UI/UX specification

Layout desktop-first dark/light neutral, sidebar 220 px, canvas center, right inspector 320 px, bottom status/job bar. Responsive minimum 1024 px untuk editor; project list dapat digunakan mobile tetapi engine tetap di host, bukan remote access by default. Keyboard shortcuts, accessible labels, focus states, reduced motion dan high-contrast status.

| Route | Isi / interaksi |
|---|---|
| `/` | Dashboard, recent project grid, New Project, status engines, storage |
| `/projects/:id` | Overview, assets, versions, job history, generated deliverables |
| `/projects/:id/capture` | Upload drag/drop, view slots, coverage, mask editor, dimension input |
| `/projects/:id/reconstruct` | Mode cards, reason, parameters, queue, quality report |
| `/projects/:id/model` | Three.js viewport, orbit/pan/zoom, grid, wireframe, object tree, materials, UV artwork, AI Blender MCP chat and revision history |
| `/projects/:id/blender` | Official MCP connection status, managed session, typed plan approval, tool timeline, reconnect, open revision in Blender |
| `/projects/:id/studio` | Scene presets, cameras, lighting, background, resolution, render queue |
| `/projects/:id/mockup` | 2D preview, slots, layer tree, perspective handles, output type, Photoshop pairing |
| `/projects/:id/batch` | Matrix artwork × camera × template, naming preview, progress/retry |
| `/library` | Local assets, materials, HDRI, scene templates, PSD templates, favorites |
| `/jobs` | Queue, logs, cancel/pause queued jobs, retry, open output |
| `/settings/engines` | Hardware, model packs, storage, backend, version/health, offline indicator |
| `/settings/privacy` | Network policy, telemetry off, export metadata, permissions, logs |

AI panel tersedia di setiap project route, menampilkan plan, evidence, warning, changes dan tombol approve bila diperlukan. UI state: idle, analyzing, needs_input, queued, running stage, blocked, succeeded, partial success, failed, canceled. Jangan pakai progress percentage palsu; gunakan stage counter + indeterminate bila engine tidak menyediakan progress. Preview low-res cepat terpisah dari final job.

Mockup UX: before/after slider, artwork drop zone, color picker, visibility layers, preview at 100%, badge output fidelity, compare beauty vs PSD composite. Model UX: camera angle thumbnails, silhouette overlays, measured vs estimated dimensions, polycount, UV checker, reset camera, export selection.

## 10. Data model dan filesystem

### 10.1 SQLite schema (konseptual)

| Table | Fields penting |
|---|---|
| projects | id UUID, title, kind, root_relpath, created_at, updated_at, archived_at |
| assets | id, project_id, kind, relpath, sha256, mime, bytes, width, height, provenance_json |
| photo_views | id, asset_id, role, mask_asset_id, camera_json, qc_json, excluded |
| model_revisions | id, project_id, parent_id, engine_id, spec_json, blend_asset_id, glb_asset_id, qc_json |
| scenes | id, project_id, model_revision_id, parent_id, spec_json, blend_asset_id |
| render_sets | id, scene_id, camera_id, settings_json, manifest_asset_id |
| mockup_recipes | id, project_id, render_set_id nullable, template_asset_id, slot_json, recipe_asset_id |
| jobs | id, project_id, type, state, idempotency_key, input_json, progress_json, attempts, lease_until, heartbeat, error_json |
| job_events | id seq, job_id, event_type, payload_json, created_at |
| artifacts | id, job_id, asset_id, role, checksum, status |
| model_packs | id, revision, manifest_json, state, install_path, verified_at |
| chat_messages | id, project_id, role, content_json, created_at |
| settings | key, value_json |

FK enabled, indexes on project_id/state/sha256, unique job idempotency within project, migrations tested rollback or backup. Job claim via atomic transaction; lease heartbeat and recovery on restart. Do not store raw secrets in SQLite; use OS Keychain or in-memory short-lived secrets.

### 10.2 Project directory

```text
FormaWorkspace/
  projects/<uuid>/
    project.json
    originals/photos/
    originals/artwork/
    analysis/masks/
    analysis/cameras/
    models/rev-0001/{model.blend,preview.glb,params.json,qc.json}
    scans/<job-id>/{sparse,dense,mesh}/
    scenes/<scene-id>/scene.blend
    renders/<render-id>/<camera-id>/{beauty.png,passes,manifest.json}
    mockups/<recipe-id>/{mockup.psd,preview.png,recipe.json}
    exports/<batch-id>/
    .jobs/<job-id>/{spec.json,logs,result.json,tmp}/
  app-data/{forma.sqlite,backups,logs}/
  library/{materials,hdri,templates}/
  packs/<engine>/<revision>/
```

Database paths relatif ke workspace; resolver rejects escape via symlink or `..`. Atomic temp file + fsync/rename for final outputs, immutable versioning, garbage collection only unreferenced cache after confirmation. Backup project export `.formaproject` ZIP dengan manifest checksums dan portable paths; DB snapshot SQLite backup API, bukan copy WAL database hidup secara naif. Restore validates archive before extraction. User dapat memindahkan workspace via supported migration.

## 11. API contracts

Local `/api/v1`, JSON error envelope `{code,message,retryable,details,job_id}`; multipart upload, binary asset streaming via authorized ID, no direct arbitrary path API. Local session cookie HttpOnly/SameSite strict dan CSRF/origin/host validation pada mutating requests; launcher bootstrap one-time token (jangan log). Disable CORS arbitrary origin. Keep engine internal ports authenticated/isolated as supported.

| Method | Endpoint | Tujuan |
|---|---|---|
| GET | `/health` | API readiness |
| GET | `/capabilities` | Supported engine modes, model readiness, resource estimates |
| POST/GET | `/projects` | Create/list |
| GET/PATCH | `/projects/{id}` | Read/update |
| POST | `/projects/{id}/assets` | Upload/import |
| GET | `/assets/{id}/content` | Authorized stream |
| POST | `/projects/{id}/analysis` | Analyze photos, returns 202 job |
| POST | `/projects/{id}/reconstructions` | Queue model generation |
| POST | `/models/{id}/revisions` | Parameter change/edit |
| POST | `/projects/{id}/scenes` | Create render scene |
| POST | `/scenes/{id}/renders` | Queue render |
| POST | `/projects/{id}/mockups` | Build recipe/PSD |
| POST | `/projects/{id}/batches` | Batch render/mockup |
| GET | `/jobs/{id}` | Job state + artifacts |
| GET | `/jobs/{id}/events` | SSE, Last-Event-ID support |
| POST | `/jobs/{id}/cancel` | Cancel request |
| POST | `/jobs/{id}/retry` | Retry compatible job |
| POST | `/projects/{id}/assistant/messages` | AI plan / SSE text |
| POST | `/assistant/plans/{id}/approve` | Execute validated plan |
| POST | `/packs/import` | Verify offline model pack |
| GET | `/engines/blender-mcp/health` | Provider, pinned versions, session readiness, safe capability summary |
| POST | `/projects/{id}/blender/sessions` | Start managed Blender/MCP session |
| POST | `/blender/sessions/{id}/plans` | Validate internal typed edit plan; no raw code |
| POST | `/blender/sessions/{id}/plans/{plan_id}/execute` | Execute approved plan, expected revision, returns job |
| POST | `/blender/sessions/{id}/commit` | Versioned BLEND/GLB export, update browser |
| DELETE | `/blender/sessions/{id}` | Close session safely; prompt if unsaved |
| POST | `/bridge/pair` | Pair Photoshop/Blender adapter |
| POST | `/bridge/jobs/claim` | Authorized plugin lease |
| POST | `/bridge/jobs/{id}/complete` | Result acknowledgment |

Sample generation request:

```json
{
  "mode": "auto",
  "photo_asset_ids": ["img_front", "img_side", "img_back"],
  "object_category": "bottle",
  "scale_anchor": {"dimension":"height","value_mm":180},
  "quality": "balanced",
  "outputs": ["blend", "glb"],
  "idempotency_key": "client-generated-uuid"
}
```

API returns `202 {job_id,state,events_url}`. Job states: queued → running → succeeded/failed/canceled; blocked waits on prerequisite; cancel_requested signals process; partial_success reserved for batch with manifest. Use 409 revision conflict, 422 validation, 413 limits, 503 missing runtime; never return success for failed export. IDs are example values, not production UUIDs.

## 12. Repository structure (proposed)

```text
forma-studio/
  apps/web/src/{routes,components,viewer,editor,stores,api,assistant}/
  apps/launcher/src-tauri/
  services/api/forma/{routers,schemas,db,auth,projects,jobs,orchestrator}/
  services/worker/forma_worker/{supervisor,registry,handlers}/
  engines/ai/{llama_adapter,prompt_templates,tool_schemas}/
  engines/vision/{quality,segmentation,contours,pose}/
  engines/reconstruction/{parametric,photogrammetry,generative,hybrid}/
  engines/blender/{scripts,presets,addon,tests}/
  engines/psd/{writer,composition,validator,fixtures}/
  integrations/photoshop-uxp/{manifest.json,src,fixtures}/
  integrations/blender-mcp/{official_adapter,mcp_client,supervisor,tool_allowlist,contracts,tests}/
  packaging/blender-mcp/{pin_manifest,offline_wheels,extension,licenses}/
  packages/contracts/{jsonschema,typescript,python}/
  assets/{demo,templates,licenses}/
  packaging/{macos,windows,linux,pack_builder,manifests}/
  tests/{unit,integration,e2e,golden,hardware,offline,security}/
  docs/{adr,api,licenses,benchmarks,user-guide}/
  scripts/{dev,build,release,verify}/
  README.md
```

Shared JSON Schema generated TS/Python types; avoid duplicate hand-maintained contracts. Monorepo source separate from external upstream clones; pin upstream commit/release in lock manifests. No weight blobs committed into Git; build artifacts stored in release staging/offline distribution.

## 13. Open-source research dan dependency selection

Snapshot angka stars dari halaman GitHub yang ditemukan pada 1 Januari 2027; angka dibulatkan sesuai tampilan sumber, dapat berbeda antar cache dan berubah. Stars merupakan sinyal adoption, bukan bukti security, kualitas, kompatibilitas, maintenance atau commercial licensing. Link langsung dipakai untuk audit. Daftar mencampur open-source permissive/copyleft dan source-available/noncommercial candidates yang sengaja ditandai; yang terakhir tidak boleh otomatis dibundel. Review exact commit, transitive dependencies, checkpoint, dataset/asset license, notices dan platform build sebelum freeze.

| Repository | Stars (approx.) | License/status yang perlu diperhatikan | Penggunaan / keputusan |
|---|---:|---|---|
| [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) | 141.5k | MIT; weights terpisah | CORE: embedded local AI runtime, vision projector |
| [mrdoob/three.js](https://github.com/mrdoob/three.js) | 123.7k | MIT | CORE: 3D browser preview |
| [tauri-apps/tauri](https://github.com/tauri-apps/tauri) | 114.4k | MIT/Apache-2.0 (verify components) | CORE candidate: app launcher, sidecar packaging |
| [fastapi/fastapi](https://github.com/fastapi/fastapi) | 105.9k | MIT | CORE: typed local API |
| [opencv/opencv](https://github.com/opencv/opencv) | 92.4k | Apache-2.0 | CORE: mask, contours, calibration, homography |
| [Blender Lab MCP (official)](https://projects.blender.org/lab/blender_mcp) | N/A — Blender Projects, bukan GitHub | GPL-3.0-or-later menurut manifest; Lab status | P0: main MCP provider, pin server + extension, restricted gateway |
| [ahujasid/mcp-for-blender](https://github.com/ahujasid/mcp-for-blender) | 40.4k | GPL-3.0-or-later since v2.4; component notices | OPTIONAL community reference; audit/disable telemetry and cloud tools |
| [danielgatis/rembg](https://github.com/danielgatis/rembg) | 26.5k | MIT code; each model separate | CORE: background removal with approved weight |
| [facebookresearch/sam2](https://github.com/facebookresearch/sam2) | 20.5k | Apache-2.0 model/code; additional BSD/asset notices | P1: promptable mask refinement, hardware gate |
| [QwenLM/Qwen3-VL](https://github.com/QwenLM/Qwen3-VL) | 20.4k | Apache-2.0 for selected 4B model; check variant | CORE: multimodal planning, classification |
| [Tencent-Hunyuan/Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) | 16.3k | Custom community license; not presumed OSI open source | P2: true multi-view shape with 2mv; license/hardware gated |
| [isl-org/Open3D](https://github.com/isl-org/Open3D) | 14.4k | MIT (verify bundled components) | OPTIONAL: geometry and point-cloud cleanup |
| [microsoft/TRELLIS.2](https://github.com/microsoft/TRELLIS.2) | 14.3k | MIT repo; review weights and dependencies | P2: high-end 3D/PBR; upstream Linux/NVIDIA >=24GB VRAM |
| [colmap/colmap](https://github.com/colmap/colmap) | 13.6k | BSD; dependency notices | P1: SfM; sparse CPU path on Mac |
| [DepthAnything/Depth-Anything-V2](https://github.com/DepthAnything/Depth-Anything-V2) | 9.5k | Small weights Apache-2.0; other variants may be noncommercial | OPTIONAL: relative depth hint, not metric ground truth |
| [VAST-AI-Research/TripoSR](https://github.com/VAST-AI-Research/TripoSR) | 7.9k | MIT upstream; audit weights/deps | P2: single-image shape; Mac CPU/native extensions need test |
| [Neywa-Labs/mlx-vlm](https://github.com/Neywa-Labs/mlx-vlm) | 6.1k | Review exact code and selected checkpoint licenses | ALTERNATIVE: Apple Silicon VLM; do not ship two runtimes until needed |
| [cdcseacave/openMVS](https://github.com/cdcseacave/openMVS) | 4.4k | AGPL-3.0; legal gate | P1 candidate: dense reconstruction and texture; verify arm64 release |
| [naver/mast3r](https://github.com/naver/mast3r) | 3.2k | CC BY-NC-SA 4.0, noncommercial | RESEARCH ONLY: do not ship commercially without permission |
| [psd-tools/psd-tools](https://github.com/psd-tools/psd-tools) | 1.5k | Verify pinned license | CORE: independent PSD inspection |
| [Agamnentzar/ag-psd](https://github.com/Agamnentzar/ag-psd) | 760 | Verify pinned license and dependencies | CORE candidate: PSD read/write; lower stars but specialized |

### 13.1 Dependency decision rules

- Use one principal stack, not every library above. P0 shortlist: llama.cpp, official Qwen GGUF, OpenCV, rembg + licensed model, Blender, official Blender Lab MCP, Three.js, FastAPI, SQLite, ag-psd, psd-tools, launcher. OpenMVS, SAM2 and heavy 3D are conditional packs.
- Do not choose based on star count alone. Assess supported architecture, CI, tags, release artifacts, issue health, license, security updates, deterministic local inference, quality on own fixtures and memory/disk.
- Prefer stable tagged release and checksums; security scan with SBOM; lock Python/JS/Rust dependencies. Record commit SHA, build date, license identifier, source URL, binary hash, model hash, and acceptance result in `dependency-lock.json`.
- GPL/AGPL: review distribution/source obligations, integration boundaries and network-use obligations if applicable; subprocess alone is not a blanket compliance guarantee. Do not enable restricted models in commercial edition until verified.
- Some repositories have specific checkpoint terms distinct from source license. For rembg use an approved model, not an arbitrary default silently downloaded. Do not distribute proprietary Photoshop or user templates without rights.

### 13.2 Primary technical references

- [Blender Lab MCP official overview](https://www.blender.org/lab/mcp-server/) — install architecture and explicit warning on LLM-generated code.
- [Official repository and README](https://projects.blender.org/lab/blender_mcp) — MCP stdio, TCP add-on and lifecycle; [manifest](https://projects.blender.org/lab/blender_mcp/src/branch/main/mcp/manifest.json) — declared license; [candidate tag v1.0.2](https://projects.blender.org/lab/blender_mcp/src/tag/v1.0.2) — evaluate and pin, not asserted latest.
- [MCP specification](https://modelcontextprotocol.io/specification/) — negotiate protocol version and inspect tool schemas; pin SDK against selected upstream.

- [llama.cpp multimodal runtime documentation](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md) — local weights and projector, internal inference server.
- [Official Qwen3-VL-4B-Instruct GGUF model card](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF) and [base model card](https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct) — selected weights, Apache-2.0, CPU/Metal support.
- [COLMAP FAQ](https://colmap.github.io/faq.html) and [installation](https://colmap.github.io/install.html) — CPU sparse path and supported GPU requirements. No assumption of CUDA on Apple Silicon.
- [OpenMVS build documentation](https://github.com/cdcseacave/openMVS/blob/develop/docs/wiki/Building.md) — describes arm64 packages and backend choices; development branch claims need verification against actual pinned release.
- [Hunyuan3D-2 README](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) — 2mv checkpoint, separated shape/texture paths.
- [TRELLIS.2 README](https://github.com/microsoft/TRELLIS.2) — upstream hardware requirements, do not claim Mac support without testing.
- [Adobe Photoshop UXP API](https://developer.adobe.com/photoshop/uxp/ps_reference/), [batchPlay](https://developer.adobe.com/photoshop/uxp/ps_reference/media/batchplay/) and [executeAsModal](https://developer.adobe.com/photoshop/uxp/ps_reference/media/executeasmodal/) — native document manipulation and modal scope.
- [Adobe offline licensing](https://helpx.adobe.com/creative-cloud/apps/manage-apps/creative-cloud-apps/internet-connection-creative-cloud-apps.html) — offline grace period varies with subscription; not perpetual offline activation.
- [ag-psd format support and limitations](https://github.com/Agamnentzar/ag-psd) — verify native Smart Object and composite round-trip, no assumptions.
- [Blender command line](https://docs.blender.org/manual/en/latest/advanced/command_line/index.html), [render passes](https://docs.blender.org/manual/en/latest/render/layers/passes.html), [Blender licensing](https://www.blender.org/about/license/) — developer references for worker, compositing and distribution.
- [Tauri sidecar documentation](https://v2.tauri.app/develop/sidecar/) — packaging local executables with platform-specific names and permissions.

## 14. Hardware targets dan resource management

Angka berikut adalah budget rancangan awal untuk diuji, bukan jaminan performa atau spesifikasi perangkat pengguna. Hardware sebenarnya belum diberikan.

| Profile | Target fungsi | Policy |
|---|---|---|
| Apple Silicon 8 GB | Lightweight parametric, small AI candidate, simple PSD | 512 preview, unload VLM sebelum Blender, 1 job, AI smaller model if validated |
| Apple Silicon 16 GB | Baseline P0, 4B quantized candidate, 2K render | Serial heavy workers, adaptive context, texture cap |
| Apple Silicon 24–32 GB | P0/P1 scan candidate, more complex rendering | CPU/Metal tested MVS, limit active memory, 4K if safe |
| Apple Silicon 64 GB+ | Larger local workloads | Still no CUDA; optional Mac-native ports only if validated |
| Linux NVIDIA 24 GB VRAM+ | Advanced generative engine candidate | Tested CUDA build and per-model requirements |
| Windows NVIDIA | Later platform support | Separate binary/model packs, test exact runtime compatibility |

Disk budget proposal: 15–30 GB free for core setup + demo/cache/workspace; large model packs and scans may need tens of GB extra. Actual installer bytes computed from release manifest. Store preview and final separately; show expected temporary disk based on input dimensions/passes; preflight minimum free space. Use LRU only for regenerable cache, not originals, PSD or final results. Never delete user work automatically.

Performance targets (initial acceptance hypotheses on baseline 16 GB Apple Silicon; measure before making product claim): UI response <200 ms for ordinary metadata actions; first viewer load <5 s for local 50k-triangle GLB; warm AI first token <10 s on bounded context/image; simple parametric preview <30 s; batch scheduling responsive while worker runs. Scan, 4K rendering and generative durations depend heavily on input and hardware; report measured median/p95 and avoid fixed promises. Stop jobs when memory pressure exceeds calibrated budget or user cancels; degrade preview resolution or unload runtime instead of spawning more workers.

## 15. Security, offline privacy dan reliability

Threat model: untrusted photo/PSD/SVG/BLEND/archive, malicious text in image, malicious web page targeting localhost, supply-chain package, arbitrary MCP tool invocation, unsafe file overwrite, bridge impersonation and disk/memory exhaustion. This is a local single-user product, not remote multi-tenant service.

- Bind loopback; validate Host header and Origin against exact local origin to mitigate DNS rebinding and cross-origin requests. SameSite session cookies + CSRF token; use one-time launch secret and rotate bridge pairing. Disable external URLs, remote MCP and telemetry in default offline profile.
- No blanket shell access to model. Strict typed tools, subprocess argv, fixed paths, restricted env, workspace allowlist, file size limits, resource/time caps. Process isolation is not a complete sandbox: use OS sandbox/least privilege where feasible, document remaining trust boundaries.
- No direct execution of scripts inside user artwork or `.blend`; `--disable-autoexec` and controlled import. Validate ZIP contents before extraction, symlinks, filenames and path canonicalization. Fuzz malformed assets in tests.
- Render/reconstruction may crash: heartbeat and lease, retry transient errors only, retain stage artifacts, mark failed explicitly, preserve original. Idempotent job specs with content hash/cache key; no partial output marked final.
- Default no analytics, no external fonts/CDN, no cloud model fallback. Provide network toggle exclusively for explicit updater/model pack download; clearly list destinations and file size. Do not send user artwork with update requests.
- Store prompt history locally, allow project export/delete with confirmation; logs redact tokens, full paths and sensitive metadata where practical. Rotating logs and diagnostic bundle preview before user shares it.
- Build signing/notarization; signed update metadata, hashes, anti-rollback policy for security-sensitive release, dependency scans and SBOM. No silent execution of downloaded custom scripts.
- Do not automatically overwrite source templates, original artwork or active Photoshop documents. Destructive operations require explicit confirmation with target path and scope.

## 16. Test strategy dan acceptance matrix

### 16.1 Test fixtures

Build own permissively licensed dataset: matte box/can/bottle/jar/tube, known dimensions, front/side/back/top views, calibrated reference mesh, 30–100 textured-object capture images, shiny/transparent failures, mask edge cases, PSD planar/curved/templates, user artwork with text and alpha, corrupt input. Store consent/source/license and expected artifacts. No external network needed for fixture tests.

### 16.2 Required tests

| Suite | Acceptance criterion |
|---|---|
| Installer clean machine | No system Python/Node/Ollama/MCP install; launch UI, bundled AI and procedural engine |
| Full offline | Disable Wi-Fi and other egress; fresh install from DMG/local pack, chat, upload, 3D, render, PSD, reopen project |
| Official MCP offline | Clean install without MCP client, initialize, inspect, approved edit, save GLB/BLEND, recover disconnected session; deny raw code/direct unauthorized socket access |
| Network | No unexpected outbound DNS/HTTP from FORMA and bundled engines; Adobe external licensing tested separately |
| AI schema | 100% executable plans validated; invalid JSON and unauthorized path fail safely |
| AI quality | ≥90% category accuracy on curated in-scope fixture target; unknown class can abstain |
| Parametric | All supported presets export valid `.blend`/GLB; bbox, normals, UV, unit conversions |
| Multi-view | Compare single vs multiple views against known shape; report per-view IoU/dimension error, no blanket accuracy claims |
| Scan | Registration/reprojection metrics, dense mesh and texture on fixture; explicit fallback for insufficient overlap |
| PSD | Open without repair, check layer integrity/masks, composite and color; Smart Object replace test when offered |
| Bridge | Pair/revoke, app busy, disconnected, duplicate claim, cancel and safe save copy |
| Batch | 3 designs × 4 cameras = 12 expected outputs per selected format; partial failures identifiable, retry only failed items |
| Recovery | Kill worker/API mid-job, restart; no corrupt published artifacts, lease recovers, originals intact |
| Security | Traversal, malicious archive, oversized decode, localhost cross-origin, token expiry and model tool injection |
| UI/accessibility | Keyboard navigation, editor undo, reduced motion, readable statuses, no fake progress |
| Packaging | Signed macOS build, arm64 compatibility, correct library paths, licenses/SBOM and checksums |

### 16.3 CI matrix

Linux x64 fast tests for schema, UI, API; macOS arm64 real-hardware tests for Metal/Blender and signed installer; Windows later. Real GPU and licensed Photoshop tests cannot be replaced by mocked CI; document manual fixture verification and save screenshots/logs in release evidence. Use unit tests with deterministic engine mocks for error paths, plus real-engine integration tests. Run golden comparisons with tolerances for floating point/render noise; benchmark same seed, camera, input size and device.

## 17. Implementation roadmap dan engineering backlog

Indicative planning for a small experienced team, not a delivery guarantee. Phase estimates are ranges for work planning, not promises. P0 release can be narrowed if phase 0 blocks; do not remove failure reporting or offline validation to meet dates.

| Phase | Indicative effort | Deliverable | Exit gate |
|---|---|---|---|
| 0 — Feasibility spikes | 1–2 weeks | Runtime, packaging, Blender, PSD, SfM/MVS proofs | Real offline demo and risk report |
| 1 — Foundation | 2–3 weeks | Local shell/API, projects, uploads, queue, model registry | Clean-machine boot and recoverable jobs |
| 2 — Built-in AI & capture | 2–3 weeks | Vision assistant, guided photos, masks, tool contracts | Validated plans and offline model inference |
| 3 — Parametric 3D & studio | 3–5 weeks | 5 presets, multi-photo fitting, viewer, rendering, official MCP core | Editable BLEND/GLB, render fixtures pass |
| 4 — Mockup core | 2–4 weeks | Layered PSD, artwork placement, simple batch, export | Photoshop opening and composite QA |
| 5 — P0 hardening | 2–3 weeks | Installer, license bundle, E2E, performance, docs | Full Offline Edition release checklist |
| 6 — Scan & native Photoshop | 4–6 weeks | SfM/MVS, advanced Blender MCP, UXP, Smart Object and batch | Supported scan and Photoshop fixture pass |
| 7 — Advanced packs | 4–8+ weeks | Generative 3D, workflow editor, complex mapping | Per-engine hardware/license gate |

Sequential nominal P0 effort 12–20 weeks; parallelization may alter calendar. Solo developer, unfamiliar stack, licensing/PSD failures or lack of test hardware can materially increase effort. Do not commit dates until feasibility spike.

### Phase 0 — Proof of concept (do first)

- [ ] S00.1 Bundle llama-server + actual Qwen GGUF/mmproj; run image analysis in airplane mode on clean Mac; measure RAM/disk and validate 10 JSON plans.
- [ ] S00.2 Build minimal browser launcher and frozen backend; run Blender headless on one box, export GLB and PNG, inspect preview in Three.js.
- [ ] S00.3 Generate layered PSD with two layers and mask via ag-psd; parse independently and open in actual Photoshop.
- [ ] S00.4 Native Smart Object spike: place embedded label, four-corner transform, replace design, save/reopen/move file. Repeat curved label; record unsupported operations. This is highest-risk commercial feature.
- [ ] S00.5 Run COLMAP CPU sparse on real 40-photo fixture and test OpenMVS arm64/CPU/Metal release candidate. Verify license before distribution; record registration, time, memory, texture quality.
- [ ] S00.6 Audit official Blender Lab MCP source, pin compatible server/extension, test offline provisioning, inspect/edit via restricted gateway and verify zero egress plus socket isolation.
- [ ] S00.7 Record ADRs: launcher, AI checkpoint, PSD backend, scan backend, license strategy. Choose one stack after evidence; no mockup of functionality presented as real.

### Phase 1 — Foundation

- [ ] S01.1 Monorepo, lint/typecheck, contracts, build pipelines, lock dependencies.
- [ ] S01.2 Launcher, local auth, static UI, settings, diagnostics, runtime manifest.
- [ ] S01.3 SQLite migrations, project CRUD, asset store, thumbnails, backup/restore.
- [ ] S01.4 Job queue, SSE, supervisor, cancel, timeout, restart/lease tests.
- [ ] S01.5 Project gallery, status panels, error UX, test project fixture.

### Phase 2 — AI and capture

- [ ] S02.1 Model registry, quantization profiles, inference adapter, idle unload.
- [ ] S02.2 Chat panel, project-scoped context, vision JSON schemas, guarded tool execution.
- [ ] S02.3 Upload multi-photo, view tagging, duplicate/blur checks, capture wizard.
- [ ] S02.4 Segmentation model with verified weights, manual mask editing, scale anchor UI.
- [ ] S02.5 AI recommendation and explicit unsupported/fallback reasons.

### Phase 3 — 3D and rendering

- [ ] S03.1 Parametric box/can/bottle/jar/tube, material presets, semantic part IDs.
- [ ] S03.2 Multi-view silhouette optimizer, quality overlay and manual corrections.
- [ ] S03.3 GLB/BLEND export, browser model viewer, dimension editor, history revisions.
- [ ] S03.4 UV artwork tools, material inspector, preset studio scenes.
- [ ] S03.5 Preview/final render, cameras, EXR/PNG pass manifest, cancellation.
- [ ] S03.7 Bundle official MCP and extension, managed session, inspect/create/edit/commit, AI typed plan and browser sync; require offline test pass.
- [ ] S03.6 Quality metrics, fixtures, docs for supported inputs and estimated scale.

### Phase 4 — PSD core

- [ ] S04.1 Blank image planar mask/warp and layer composition recipe.
- [ ] S04.2 Render-to-PSD assembler, independent validator, composite QA.
- [ ] S04.3 Artwork slots, replace/re-render UI, batch export naming and manifest.
- [ ] S04.4 Native bridge prototype behind feature flag if S00.4 passes; otherwise offer layered export and dynamic mockup only.

### Phase 5 — Release

- [ ] S05.1 Full offline packaging including weights, Blender and official MCP server/extension; no manual install.
- [ ] S05.2 Clean machine tests, model integrity, offline network validation, recovery and security.
- [ ] S05.3 Hardware benchmarks, safe default settings, user help and limitations page.
- [ ] S05.4 Signed DMG, licenses, SBOM, rollback, checksum release artifacts.

### Phase 6 — Production extension

- [ ] S06.1 COLMAP SfM UI, dense adapter, texture, point/mesh viewer and scan QC.
- [ ] S06.2 Advanced official MCP: iterative multi-view refinement, additional audited tools, optional external Blender pairing and multi-instance recovery.
- [ ] S06.3 Photoshop UXP pairing, native Smart Object fixture support and existing template batch.
- [ ] S06.4 More planar/curved mockup types, advanced texture projection and reusable recipes.

### Phase 7 — Advanced

- [ ] S07.1 Single-image adapter and true multi-view adapter, platform gates.
- [ ] S07.2 Approved model pack import/install, isolated dependencies and disk budgets.
- [ ] S07.3 DAG editor using typed nodes, topology validation, resume/cache.
- [ ] S07.4 Cloth/pouch, transparent/glossy workflows, animation and custom camera paths.
- [ ] S07.5 Windows/Linux builds and optional LAN mode only after separate security review.

## 18. Risk register

Official MCP promotion to P0 adds integration and security effort to Phase 0/3. Existing schedule estimates are baseline v1.0 and must be recalculated after the MCP spike; do not treat them as a committed delivery date.

| Risk | Severity | Mitigation / fallback |
|---|---|---|
| PSD Smart Object cannot faithfully round-trip | High | Phase 0 proof; use UXP native; fallback layered PSD + rerender recipe |
| Mac cannot run specific 3D models | High | Parametric default, capability gating; CPU/Metal tested scan; no silent cloud |
| Model weights missing/too large | High | Full offline installer, signed packs, integrity and free-space checks |
| Multi-photo inconsistency / shiny products | High | Capture wizard, masks, quality report, manual dimensions and parametric fallback |
| AI hallucinates geometry/measurement | High | Schema checks, human corrections, deterministic fitting, explicit estimated values |
| GPL/AGPL/custom license conflicts | High | Audit early, independent distribution/legal review or replace engine |
| Photoshop plugin lifecycle/license | High | Optional host, job blocked state, native-independent layered export |
| Memory pressure and crash | High | Sequential heavy jobs, adaptive resolution/context, unload, recovery |
| Color/shadow mismatches | Medium | Linear workflow, golden fixtures, reference beauty comparison |
| User files overwritten | High | Immutable originals, revisions, explicit confirmations, save copy |
| Localhost attacks / arbitrary code via MCP | High | Auth/origin, allowlist, no arbitrary execution, scope isolation |
| Dependency drift and supply-chain compromise | High | Version locks, SBOM, signatures, security scanning, offline packaging |
| Browser 3D different from Blender final | Medium | Mark preview approximation, use Blender preview render for final look |

## 19. MVP release definition dan demo script

A release counts as P0 only when all of the following work with network disconnected on a clean supported machine:

1. User opens FORMA installer and launches local website without Terminal, separate AI installation, account or API key.
2. Built-in AI analyzes 3–6 photos of a bottle, labels view roles, suggests preset and acknowledges missing information.
3. User sets real height, corrects mask, generates editable model, inspects GLB and adjusts dimensions.
4. User imports artwork, places it on UV, chooses studio preset and three cameras.
5. Generate Blender scene, PNG render, layered PSD and recipe; all files exist, open and pass fixture validation.
6. If Photoshop is connected and Smart Object support is verified, replace artwork in PSD and reopen; otherwise output is explicitly layered/rerenderable, not advertised as native Smart Object.
7. Restart application, open project and verify history, artifacts and original images. Cancel/retry a failed job safely. No network egress or hidden downloads in core path.

P0 additionally requires built-in AI → official Blender Lab MCP → approved scene edit → versioned BLEND/GLB → browser refresh offline. P1 acceptance extends to real dense multi-photo scan, advanced restricted Blender MCP interaction, Photoshop bridge with native Smart Object on supported templates, and batch outputs. P2 true generative multi-view is optional and must pass model-specific license/hardware checks. The app must never expose unsupported features as ready just because their buttons exist.

## 20. Decisions to validate before coding production

| ADR | Proposed choice | What must be verified |
|---|---|---|
| ADR-001 | Mac Apple Silicon first, local browser with launcher | User hardware, deployment target, OS version |
| ADR-002 | llama.cpp + Qwen3-VL 4B GGUF built in | Actual model/projector compatibility, RAM, speed, license |
| ADR-003 | Parametric packaging before universal 3D | Product priority and acceptable approximation |
| ADR-004 | Headless bpy production + official Blender Lab MCP P0 | Pin server/extension, typed tool coverage, offline provisioning, isolation, GPL obligations |
| ADR-005 | COLMAP + optional OpenMVS | Real Mac dense output, binary and license |
| ADR-006 | layered PSD default, UXP-native advanced | Photoshop versions, round-trip fixtures, user licensing |
| ADR-007 | Full offline core, model packs for heavy AI | Installer disk size, update workflow, model distribution rights |
| ADR-008 | Local single-user, no cloud or remote mode default | Privacy expectation and future collaboration needs |

The implementation choices above are recommendations made without exact laptop specifications, budget, team size, commercial licensing model, or Photoshop version. Official Blender Lab MCP has been selected from public documentation/search index, not verified by executing its code. No repository code was cloned/run, no model weights downloaded, no benchmark executed, and no actual PSD/3D application built in this planning document. Star counts and upstream descriptions were researched, while hardware behavior, model pack availability, precise license compliance, and file compatibility remain release gates. Use the plan as an implementation blueprint rather than evidence that integration already works.

**End-state:** one local workspace, one installer, built-in AI and deterministic creative tools; single or multiple photos in → editable 3D, studio render and reusable mockup out, with transparent quality limitations and no cloud dependency for the supported core.
