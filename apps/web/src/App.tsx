import { useCallback, useEffect, useMemo, useState } from "react";
import { api, CapabilitiesResponse, EngineSettings, ensureSession, JobRecord, ProjectDetail, ProjectSummary } from "./api/client";
import { ModelViewer } from "./viewer/ModelViewer";

type Tab = "dashboard" | "capture" | "reconstruct" | "model" | "studio" | "mockup" | "engines";
type Preset = "triposr_ai" | "photo_fit" | "bottle" | "box" | "can" | "jar" | "tube" | "custom";

function hexToSrgb(hex: string): [number, number, number, number] {
  const clean = hex.replace("#", "");
  if (clean.length !== 6) return [0.88, 0.89, 0.91, 1.0];
  return [
    parseInt(clean.slice(0, 2), 16) / 255,
    parseInt(clean.slice(2, 4), 16) / 255,
    parseInt(clean.slice(4, 6), 16) / 255,
    1.0,
  ];
}

interface ParsedQc {
  blur?: string;
  exposure?: string;
  mask?: string;
  category_hint?: string;
  warnings?: string[];
}

interface ReferenceQa {
  available?: boolean;
  verdict?: "PASS" | "NEEDS_REVIEW" | "LOW_MATCH" | "UNAVAILABLE";
  silhouette_iou?: number;
  ssim?: number;
  color_match?: number;
  summary?: string;
}

interface RevisionQc {
  retopo_quad?: boolean;
  uv_unwrapped?: boolean;
  cycles_baked?: boolean;
  reference_qa?: ReferenceQa;
}

function parseRevisionQc(raw?: string): RevisionQc {
  if (!raw) return {};
  try {
    return JSON.parse(raw) as RevisionQc;
  } catch {
    return {};
  }
}

function statusLabel(availability: string): string {
  if (availability === "ready") return "Ready";
  if (availability === "blocked_security") return "Security Gate";
  if (availability === "unavailable") return "Setup Needed";
  return availability;
}

function parseQc(raw: string): ParsedQc {
  try {
    return JSON.parse(raw) as ParsedQc;
  } catch {
    return {};
  }
}

export function App() {
  const [tab, setTab] = useState<Tab>("dashboard");
  const [caps, setCaps] = useState<CapabilitiesResponse | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [activeProject, setActiveProject] = useState<ProjectDetail | null>(null);
  const [newTitle, setNewTitle] = useState("Bottle Packaging Demo");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [activeJob, setActiveJob] = useState<JobRecord | null>(null);
  const [busyLabel, setBusyLabel] = useState<string | null>(null);
  const [busySeconds, setBusySeconds] = useState(0);

  useEffect(() => {
    if (!busyLabel) {
      setBusySeconds(0);
      return;
    }
    const start = Date.now();
    const timer = window.setInterval(() => {
      setBusySeconds(Math.floor((Date.now() - start) / 1000));
    }, 500);
    return () => window.clearInterval(timer);
  }, [busyLabel]);

  // Parametric controls
  const [preset, setPreset] = useState<Preset>("triposr_ai");
  const [customShape, setCustomShape] = useState<"lathe" | "box">("lathe");
  const [includeCap, setIncludeCap] = useState(true);
  const [depthScale, setDepthScale] = useState("0.30");
  const [subsurfLevel, setSubsurfLevel] = useState(2);
  const [topologyMode, setTopologyMode] = useState<"clean_quad" | "raw_subsurf">("clean_quad");
  const [heightMm, setHeightMm] = useState(180);
  const [diameterMm, setDiameterMm] = useState(65);
  const [topDiameterMm, setTopDiameterMm] = useState(44);
  const [bottomDiameterMm, setBottomDiameterMm] = useState(60);
  const [widthMm, setWidthMm] = useState(70);
  const [depthMm, setDepthMm] = useState(50);
  const [bevelMm, setBevelMm] = useState(3);
  const [baseColorHex, setBaseColorHex] = useState("#e2e4e8");
  const [roughness, setRoughness] = useState("0.30");
  const [metallic, setMetallic] = useState("0.00");
  const [transmission, setTransmission] = useState("0.00");
  const [wireframe, setWireframe] = useState(false);
  const [studioPreset, setStudioPreset] = useState("studio_softbox");
  const [cameraAngle, setCameraAngle] = useState("three_quarter");

  // Engine Settings & UXP Pairing state
  const [engineCfg, setEngineCfg] = useState<EngineSettings | null>(null);
  const [settingsSavedMsg, setSettingsSavedMsg] = useState<string | null>(null);
  const [uxpToken, setUxpToken] = useState<string | null>(null);
  const [blenderStatusMsg, setBlenderStatusMsg] = useState<string | null>(null);
  const [splitNotice, setSplitNotice] = useState<string | null>(null);

  // Assistant state
  const [chatInput, setChatInput] = useState("");
  const [chatLog, setChatLog] = useState<Array<{ role: string; text: string }>>([]);

  const refreshProjects = useCallback(async () => {
    const res = await api.listProjects();
    setProjects(res.items);
  }, []);

  const openProject = useCallback(async (id: string) => {
    const detail = await api.getProject(id);
    setActiveProject(detail);
    return detail;
  }, []);

  useEffect(() => {
    void (async () => {
      try {
        await ensureSession();
        const [c, p, s] = await Promise.all([api.getCapabilities(), api.listProjects(), api.getEngineSettings()]);
        setCaps(c);
        setProjects(p.items);
        setEngineCfg(s);
      } catch (err) {
        setErrorMsg(String(err));
      }
    })();
  }, []);

  const pollJob = useCallback(
    async (jobId: string, projectId: string): Promise<ProjectDetail | null> => {
      for (let i = 0; i < 600; i++) {
        const job = await api.getJob(jobId);
        setActiveJob(job);
        if (["succeeded", "failed", "canceled", "partial_success"].includes(job.state)) {
          const updated = await openProject(projectId);
          if (job.state === "failed" && job.error) {
            setErrorMsg(`[${job.error.code}] ${job.error.message}`);
          }
          return updated;
        }
        await new Promise((r) => setTimeout(r, 350));
      }
      return null;
    },
    [openProject]
  );

  const photos = useMemo(
    () => activeProject?.assets.filter((a) => a.kind === "photo") ?? [],
    [activeProject]
  );
  const artworks = useMemo(
    () => activeProject?.assets.filter((a) => a.kind === "artwork") ?? [],
    [activeProject]
  );
  const qcByAssetId = useMemo(() => {
    const map = new Map<string, { role: string; mask_asset_id: string | null; qc: ParsedQc }>();
    for (const v of activeProject?.photo_views ?? []) {
      map.set(v.asset_id, { role: v.role, mask_asset_id: v.mask_asset_id, qc: parseQc(v.qc_json) });
    }
    return map;
  }, [activeProject]);

  const detectedCategory = useMemo(() => {
    for (const v of activeProject?.photo_views ?? []) {
      const hint = parseQc(v.qc_json).category_hint;
      if (hint && ["bottle", "box", "can", "jar", "tube"].includes(hint)) {
        return hint as Preset;
      }
    }
    return null;
  }, [activeProject]);

  const handleCreateProject = async () => {
    try {
      setErrorMsg(null);
      const created = await api.createProject(newTitle.trim() || "Untitled Project");
      await refreshProjects();
      await openProject(created.id);
      setTab("capture"); // Always start cleanly at Step 01!
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const handleUpload = async (files: FileList | null, kind: "photo" | "artwork") => {
    if (!files || !activeProject || files.length === 0) return;
    try {
      setErrorMsg(null);
      setSplitNotice(null);
      setBusyLabel(kind === "photo" ? "Uploading & analyzing multi-view sheet..." : "Uploading artwork...");
      let totalSplits = 0;
      for (const f of Array.from(files)) {
        const uploaded = (await api.uploadAsset(activeProject.id, f, kind)) as unknown as {
          split_views?: Array<{ asset_id: string; role: string }>;
        };
        if (uploaded.split_views && uploaded.split_views.length > 0) {
          totalSplits += uploaded.split_views.length;
        }
      }
      if (totalSplits > 0) {
        setSplitNotice(
          `Multi-view sheet detected: automatically split into ${totalSplits} separate views (front/side/back/top) ready for 3D.`
        );
      }
      await openProject(activeProject.id);
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleRunAnalysis = async () => {
    if (!activeProject || photos.length === 0) return;
    try {
      setErrorMsg(null);
      setBusyLabel("Analyzing photos & generating masks...");
      const accepted = await api.startAnalysis(
        activeProject.id,
        photos.map((p) => p.id)
      );
      await pollJob(accepted.job_id, activeProject.id);
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleGenerateModel = async () => {
    if (!activeProject) return;
    try {
      setErrorMsg(null);
      setBusyLabel(preset === "triposr_ai" ? "Running offline TripoSR AI 3D..." : "Building 3D model in Blender...");
      const artwork = artworks[0];
      const accepted = await api.startReconstruction(activeProject.id, {
        mode: preset === "triposr_ai" ? "single_image_ai" : "parametric",
        photo_asset_ids: photos.map((p) => p.id),
        object_category: preset === "triposr_ai" ? "unknown" : preset,
        scale_anchor: { dimension: "height", value_mm: heightMm },
        parametric: {
          schema_version: 1,
          preset: preset === "triposr_ai" ? "photo_fit" : preset,
          custom_shape: customShape,
          include_cap: includeCap,
          depth_scale: Number(depthScale) || 0.3,
          subsurf_level: subsurfLevel,
          topology_mode: topologyMode,
          dimensions_mm:
            preset === "box" || (preset === "custom" && customShape === "box")
              ? { height_mm: heightMm, width_mm: widthMm, depth_mm: depthMm, bevel_mm: bevelMm }
              : preset === "custom"
                ? {
                    height_mm: heightMm,
                    diameter_mm: diameterMm,
                    top_diameter_mm: topDiameterMm,
                    bottom_diameter_mm: bottomDiameterMm,
                  }
                : { height_mm: heightMm, diameter_mm: diameterMm, width_mm: widthMm },
          scale_source: "user_measurement",
          material: {
            base_color_srgb: hexToSrgb(baseColorHex),
            roughness: Number(roughness) || 0.3,
            metallic: Number(metallic) || 0.0,
            transmission: Number(transmission) || 0.0,
          },
          artwork_asset_id: artwork?.id ?? null,
        },
      });
      await pollJob(accepted.job_id, activeProject.id);
      setTab("model");
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleRenderStudio = async () => {
    if (!activeProject?.active_model_revision_id) return;
    try {
      setErrorMsg(null);
      setBusyLabel("Rendering Cycles studio image...");
      const scene = await api.createScene(activeProject.id, {
        model_revision_id: activeProject.active_model_revision_id,
        preset: studioPreset,
        camera_angle: cameraAngle,
        resolution: [768, 768],
      });
      const accepted = await api.startRender(scene.id, {
        camera_angle: cameraAngle,
        resolution: [768, 768],
      });
      await pollJob(accepted.job_id, activeProject.id);
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleGeneratePsd = async (fidelity: "layered_psd" | "native_smart_object") => {
    if (!activeProject) return;
    const latestRender =
      activeProject.renders[0]?.beauty_asset_id || activeProject.assets.find((a) => a.kind === "render")?.id;
    if (!latestRender) {
      setErrorMsg("Render a studio view in Step 04 before generating a PSD mockup.");
      return;
    }
    try {
      setErrorMsg(null);
      setBusyLabel("Building & validating layered PSD...");
      const artwork = artworks[0];
      const accepted = await api.startMockup(activeProject.id, {
        render_asset_id: latestRender,
        artwork_asset_id: artwork?.id ?? null,
        fidelity_requested: fidelity,
      });
      await pollJob(accepted.job_id, activeProject.id);
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleSaveEngineSettings = async () => {
    if (!engineCfg) return;
    try {
      setErrorMsg(null);
      setSettingsSavedMsg(null);
      const res = await api.updateEngineSettings({
        blender_bin: engineCfg.blender_bin,
        llama_server_bin: engineCfg.llama_server_bin,
        vlm_model_path: engineCfg.vlm_model_path,
        vlm_mmproj_path: engineCfg.vlm_mmproj_path,
        llama_compute_mode: engineCfg.llama_compute_mode,
        colmap_bin: engineCfg.colmap_bin,
        mcp_port: engineCfg.mcp_port,
      });
      setEngineCfg(res.settings);
      setCaps(res.capabilities);
      setSettingsSavedMsg("Engine configuration saved and re-probed.");
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const handlePairUxp = async () => {
    try {
      setErrorMsg(null);
      const res = await api.pairUxpBridge();
      setUxpToken(res.pairing_token);
      if (engineCfg) setEngineCfg({ ...engineCfg, uxp_pairing_active: true });
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const handleRevokeUxp = async () => {
    try {
      setErrorMsg(null);
      await api.revokeUxpBridge();
      setUxpToken(null);
      if (engineCfg) setEngineCfg({ ...engineCfg, uxp_pairing_active: false });
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const handleOpenRefsInBlender = async () => {
    if (!activeProject) return;
    try {
      setErrorMsg(null);
      setBusyLabel("Building TripoSR AI 3D + Clean Quad Subsurf & Launching Blender...");
      const res = await api.openReferencesInBlender(activeProject.id);
      await openProject(activeProject.id);
      setBlenderStatusMsg(`Model 3D sudah dibuka di ${res.blender_version}. Siap render studio atau ekspor ke Layered PSD.`);
      setTab("studio"); // Automatically advance to next step (Export / Studio Render -> PSD)
    } catch (err) {
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleOpenInBlender = async (revisionId: string) => {
    try {
      setErrorMsg(null);
      setBusyLabel("Opening editable copy in Blender 5.3...");
      setBlenderStatusMsg("Launching Blender...");
      const res = await api.openInBlender(revisionId);
      setBlenderStatusMsg(`Opened in ${res.blender_version} (${res.working_copy_relpath})`);
    } catch (err) {
      setBlenderStatusMsg(null);
      setErrorMsg(String(err));
    } finally {
      setBusyLabel(null);
    }
  };

  const handleRevealInFinder = async (revisionId: string) => {
    try {
      setErrorMsg(null);
      const res = await api.revealInFinder(revisionId);
      setBlenderStatusMsg(`Revealed in Finder: ${res.relpath}`);
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const handleChatSend = async () => {
    if (!activeProject || !chatInput.trim()) return;
    const text = chatInput.trim();
    setChatInput("");
    setChatLog((prev) => [...prev, { role: "user", text }]);
    try {
      const res = await api.sendAssistantMessage(activeProject.id, text);
      setChatLog((prev) => [...prev, { role: "assistant", text: res.message }]);
    } catch (err) {
      setErrorMsg(String(err));
    }
  };

  const activeRevision =
    activeProject?.revisions.find((r) => r.id === activeProject.active_model_revision_id) ||
    activeProject?.revisions[0] ||
    null;
  const activeRevQc = useMemo(() => parseRevisionQc(activeRevision?.qc_json), [activeRevision]);
  const glbUrl = activeRevision ? `/api/v1/assets/${activeRevision.glb_asset_id}/content` : null;

  const readyCount = caps?.engines.filter((e) => e.availability === "ready").length ?? 0;
  const totalEngines = caps?.engines.length ?? 0;

  const pipelineSteps: Array<{ id: Tab; num: string; label: string; done: boolean }> = [
    { id: "capture", num: "1", label: "Capture & QC", done: (activeProject?.photo_views.length ?? 0) > 0 },
    { id: "reconstruct", num: "2", label: "Reconstruct", done: (activeProject?.revisions.length ?? 0) > 0 },
    { id: "model", num: "3", label: "3D Model", done: Boolean(activeRevision) },
    { id: "studio", num: "4", label: "Studio Render", done: (activeProject?.renders.length ?? 0) > 0 },
    { id: "mockup", num: "5", label: "Mockup PSD", done: (activeProject?.mockups.length ?? 0) > 0 },
  ];

  const isPipelineTab = ["capture", "reconstruct", "model", "studio", "mockup"].includes(tab);

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">FORMA</span>
          {activeProject && (
            <>
              <span className="divider-v" />
              <span className="project-crumb">{activeProject.title}</span>
            </>
          )}
        </div>
        <div className="row">
          <button className="status-chip" onClick={() => setTab("engines")} style={{ cursor: "pointer" }}>
            <span className="dot ready" />
            <span>
              {readyCount}/{totalEngines} Engines Ready
            </span>
          </button>
          <span className="status-chip">Offline Local</span>
        </div>
      </header>

      <nav className="sidebar" aria-label="Workspace navigation">
        <div className="nav-section">Workspace</div>
        <button className={`nav-btn ${tab === "dashboard" ? "active" : ""}`} onClick={() => setTab("dashboard")}>
          <span>Projects</span>
        </button>

        <div className="nav-section">Production Pipeline</div>
        {pipelineSteps.map((s) => (
          <button key={s.id} className={`nav-btn ${tab === s.id ? "active" : ""}`} onClick={() => setTab(s.id)}>
            <span>{s.label}</span>
            <span className="nav-step">{s.done ? "✓" : `0${s.num}`}</span>
          </button>
        ))}

        <div className="nav-section">System</div>
        <button className={`nav-btn ${tab === "engines" ? "active" : ""}`} onClick={() => setTab("engines")}>
          <span>Engines & Offline</span>
        </button>
      </nav>

      <main className="main">
        {activeProject && isPipelineTab && (
          <div className="stepper" role="navigation" aria-label="Pipeline steps">
            {pipelineSteps.map((s) => (
              <button
                key={s.id}
                className={`step-pill ${tab === s.id ? "active" : ""} ${s.done ? "done" : ""}`}
                onClick={() => setTab(s.id)}
              >
                <span className="step-num">{s.done ? "✓" : s.num}</span>
                <span>{s.label}</span>
              </button>
            ))}
          </div>
        )}

        {errorMsg && (
          <div className="error-banner" role="alert">
            {errorMsg}
          </div>
        )}

        {tab === "dashboard" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">Projects</h1>
                <p className="page-sub">Local-first packaging studio. All files stay on this Mac.</p>
              </div>
            </div>

            <div className="card">
              <h3>Create New Project</h3>
              <div className="row">
                <input
                  id="project-title"
                  name="projectTitle"
                  style={{ minWidth: 260 }}
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Project title"
                  aria-label="Project title"
                />
                <button className="primary" onClick={handleCreateProject}>
                  New Project
                </button>
              </div>
            </div>

            <div className="grid-2">
              {projects.length === 0 ? (
                <div className="card-subtle" style={{ gridColumn: "1 / -1", color: "var(--text-secondary)" }}>
                  No projects yet. Create one above to start offline packaging reconstruction.
                </div>
              ) : (
                projects.map((p) => (
                  <div key={p.id} className="card-subtle">
                    <div className="between">
                      <strong>{p.title}</strong>
                      <span className="tier-tag">{p.kind}</span>
                    </div>
                    <div className="engine-meta">
                      {p.id.slice(0, 8)} · Updated {p.updated_at.slice(0, 10)}
                    </div>
                    <div className="row" style={{ marginTop: 12 }}>
                      <button
                        className="primary"
                        onClick={() => {
                          void openProject(p.id);
                          setTab("capture");
                        }}
                      >
                        Open
                      </button>
                      <a className="link-btn" href={`/api/v1/projects/${p.id}/backup`}>
                        Backup ZIP
                      </a>
                    </div>
                  </div>
                ))
              )}
            </div>
          </>
        )}

        {tab === "capture" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">01 · Capture & Photo QC</h1>
                <p className="page-sub">Upload product photos & label artwork, run QC, then continue to 3D reconstruction.</p>
              </div>
            </div>
            <div className="card">
              {!activeProject ? (
                <p style={{ color: "var(--text-secondary)", margin: 0 }}>Select or create a project first.</p>
              ) : (
                <>
                  <div className="grid-2">
                    <div className="upload-zone">
                      <label htmlFor="upload-photos">
                        Product Reference Photos (1–12 views · JPEG / PNG / WebP)
                        <input
                          id="upload-photos"
                          name="photos"
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          multiple
                          onChange={(e) => void handleUpload(e.target.files, "photo")}
                        />
                      </label>
                    </div>
                    <div className="upload-zone">
                      <label htmlFor="upload-artwork">
                        Label Artwork (Optional · Original PNG / JPEG)
                        <input
                          id="upload-artwork"
                          name="artwork"
                          type="file"
                          accept="image/jpeg,image/png,image/webp"
                          onChange={(e) => void handleUpload(e.target.files, "artwork")}
                        />
                      </label>
                    </div>
                  </div>

                  {splitNotice && (
                    <div className="status-chip" style={{ marginTop: 14, color: "var(--ok)" }}>
                      <span className="dot ready" />
                      {splitNotice}
                    </div>
                  )}

                  {photos.length > 0 && (
                    <>
                      <div className="nav-section" style={{ padding: "16px 0 4px" }}>
                        Uploaded Product Photos ({photos.length})
                      </div>
                      <div className="thumb-grid">
                        {photos.map((photo) => {
                          const qcEntry = qcByAssetId.get(photo.id);
                          return (
                            <div key={photo.id} className="thumb-card">
                              <img
                                className="thumb-img"
                                src={`/api/v1/assets/${photo.id}/content`}
                                alt="Uploaded product reference"
                              />
                              <div className="thumb-body">
                                <div className="between">
                                  <span>{qcEntry ? qcEntry.role : "pending QC"}</span>
                                  {qcEntry?.qc.category_hint && (
                                    <span className="tier-tag">{qcEntry.qc.category_hint}</span>
                                  )}
                                </div>
                                {qcEntry && (
                                  <div>
                                    Blur: {qcEntry.qc.blur} · Mask: {qcEntry.qc.mask}
                                  </div>
                                )}
                              </div>
                            </div>
                          );
                        })}
                        {Array.from(qcByAssetId.values())
                          .filter((v) => v.mask_asset_id)
                          .map((v) => (
                            <div key={v.mask_asset_id} className="thumb-card">
                              <img
                                className="thumb-img"
                                style={{ objectFit: "contain", padding: 6 }}
                                src={`/api/v1/assets/${v.mask_asset_id}/content`}
                                alt="AI background removed cutout"
                              />
                              <div className="thumb-body">
                                <strong>AI Cutout (BG Removed)</strong>
                                <span>u2net offline ({v.role})</span>
                              </div>
                            </div>
                          ))}
                      </div>
                    </>
                  )}

                  {artworks.length > 0 && (
                    <>
                      <div className="nav-section" style={{ padding: "16px 0 4px" }}>
                        Label Artwork ({artworks.length})
                      </div>
                      <div className="thumb-grid">
                        {artworks.map((art) => (
                          <div key={art.id} className="thumb-card">
                            <img
                              className="thumb-img"
                              src={`/api/v1/assets/${art.id}/content`}
                              alt="Uploaded label artwork"
                            />
                            <div className="thumb-body">
                              <strong>Label Slot</strong>
                              <span>
                                {art.width}×{art.height}px
                              </span>
                            </div>
                          </div>
                        ))}
                      </div>
                    </>
                  )}

                  {blenderStatusMsg && (
                    <div className="status-chip" style={{ marginTop: 14, color: "var(--ok)" }}>
                      <span className="dot ready" />
                      {blenderStatusMsg}
                    </div>
                  )}

                  <div className="step-footer">
                    <button
                      className="secondary"
                      disabled={photos.length === 0 || Boolean(busyLabel)}
                      onClick={handleRunAnalysis}
                    >
                      {busyLabel || (activeProject.photo_views.length > 0 ? "Re-run AI Cutout & QC" : "Run AI Cutout & QC")}
                    </button>
                    <div className="row">
                      <button
                        className="primary"
                        disabled={(photos.length === 0 && artworks.length === 0) || Boolean(busyLabel)}
                        onClick={() => void handleOpenRefsInBlender()}
                      >
                        Build AI 3D & Open in Blender →
                      </button>
                      <button
                        className="secondary"
                        disabled={Boolean(busyLabel)}
                        onClick={() => setTab("reconstruct")}
                      >
                        Or Build 3D in Web (Optional) →
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          </>
        )}

        {tab === "reconstruct" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">02 · Parametric Reconstruction</h1>
                <p className="page-sub">Confirm packaging preset and real-world dimensions, then build the 3D model.</p>
              </div>
            </div>
            <div className="card">
              {!activeProject ? (
                <p style={{ color: "var(--text-secondary)", margin: 0 }}>Select or create a project first.</p>
              ) : (
                <>
                  {(photos.length > 0 || artworks.length > 0) && (
                    <div className="ref-strip">
                      {photos[0] && (
                        <img
                          className="ref-mini"
                          src={`/api/v1/assets/${photos[0].id}/content`}
                          alt="Reference"
                        />
                      )}
                      {artworks[0] && (
                        <img
                          className="ref-mini"
                          src={`/api/v1/assets/${artworks[0].id}/content`}
                          alt="Label"
                        />
                      )}
                      <div>
                        <div style={{ fontWeight: 500, fontSize: 12 }}>
                          Using {photos.length} reference photo{photos.length === 1 ? "" : "s"}
                          {artworks.length > 0 ? ` + ${artworks.length} label artwork` : ""}
                        </div>
                        <div className="engine-meta" style={{ marginTop: 2 }}>
                          {detectedCategory
                            ? `Suggested preset from photo QC: ${detectedCategory}`
                            : "Dimensions use your measurement anchor below."}
                        </div>
                      </div>
                    </div>
                  )}

                  <div className="grid-2">
                    <label htmlFor="preset-select">
                      Packaging Preset
                      <select
                        id="preset-select"
                        name="preset"
                        value={preset}
                        onChange={(e) => setPreset(e.target.value as Preset)}
                      >
                        <option value="triposr_ai">AI 3D Reconstruction (TripoSR Offline — Any Object)</option>
                        <option value="bottle">Bottle</option>
                        <option value="box">Box</option>
                        <option value="can">Can</option>
                        <option value="jar">Jar</option>
                        <option value="tube">Tube</option>
                        <option value="custom">Custom Packaging</option>
                      </select>
                    </label>
                    {preset === "triposr_ai" && (
                      <>
                        <label htmlFor="topology-mode">
                          Topology & Retopology Pipeline
                          <select
                            id="topology-mode"
                            name="topologyMode"
                            value={topologyMode}
                            onChange={(e) => setTopologyMode(e.target.value as "clean_quad" | "raw_subsurf")}
                          >
                            <option value="clean_quad">Clean Quad Remesh + Color Transfer + PBR (Recommended)</option>
                            <option value="raw_subsurf">Fast Smooth + Subsurf Only</option>
                          </select>
                        </label>
                        <label htmlFor="subsurf-level">
                          Subdivision Surface (Subsurf Smoothness)
                          <select
                            id="subsurf-level"
                            name="subsurfLevel"
                            value={subsurfLevel}
                            onChange={(e) => setSubsurfLevel(Number(e.target.value))}
                          >
                            <option value={2}>Level 2 — Ultra Smooth (Recommended)</option>
                            <option value={1}>Level 1 — Balanced Smooth</option>
                            <option value={0}>Off — Base Quad Mesh</option>
                          </select>
                        </label>
                      </>
                    )}
                    {preset === "photo_fit" && (
                      <label htmlFor="depth-scale">
                        3D Depth / Thickness Ratio (0.15 flat plate – 1.00 full round)
                        <input
                          id="depth-scale"
                          name="depthScale"
                          type="number"
                          step="0.05"
                          min="0.12"
                          max="1.0"
                          value={depthScale}
                          onChange={(e) => setDepthScale(e.target.value)}
                        />
                      </label>
                    )}
                    {preset === "custom" && (
                      <label htmlFor="custom-shape-select">
                        Custom Shape Base
                        <select
                          id="custom-shape-select"
                          name="customShape"
                          value={customShape}
                          onChange={(e) => setCustomShape(e.target.value as "lathe" | "box")}
                        >
                          <option value="lathe">Rotational / Lathe (Bottle, Cup, Vase)</option>
                          <option value="box">Extruded Box (Carton, Block, Case)</option>
                        </select>
                      </label>
                    )}
                    <label htmlFor="height-mm">
                      Height (mm · user measurement)
                      <input
                        id="height-mm"
                        name="heightMm"
                        type="number"
                        min={10}
                        max={1000}
                        value={heightMm}
                        onChange={(e) => setHeightMm(Number(e.target.value))}
                      />
                    </label>
                    {preset === "box" || (preset === "custom" && customShape === "box") ? (
                      <>
                        <label htmlFor="width-mm">
                          Width (mm)
                          <input
                            id="width-mm"
                            name="widthMm"
                            type="number"
                            min={10}
                            max={1000}
                            value={widthMm}
                            onChange={(e) => setWidthMm(Number(e.target.value))}
                          />
                        </label>
                        <label htmlFor="depth-mm">
                          Depth (mm)
                          <input
                            id="depth-mm"
                            name="depthMm"
                            type="number"
                            min={10}
                            max={1000}
                            value={depthMm}
                            onChange={(e) => setDepthMm(Number(e.target.value))}
                          />
                        </label>
                        {preset === "custom" && (
                          <label htmlFor="bevel-mm">
                            Corner Bevel (mm)
                            <input
                              id="bevel-mm"
                              name="bevelMm"
                              type="number"
                              min={0}
                              max={30}
                              value={bevelMm}
                              onChange={(e) => setBevelMm(Number(e.target.value))}
                            />
                          </label>
                        )}
                      </>
                    ) : preset === "custom" ? (
                      <>
                        <label htmlFor="top-diameter-mm">
                          Top Diameter (mm)
                          <input
                            id="top-diameter-mm"
                            name="topDiameterMm"
                            type="number"
                            min={10}
                            max={1000}
                            value={topDiameterMm}
                            onChange={(e) => setTopDiameterMm(Number(e.target.value))}
                          />
                        </label>
                        <label htmlFor="diameter-mm">
                          Middle Diameter (mm)
                          <input
                            id="diameter-mm"
                            name="diameterMm"
                            type="number"
                            min={10}
                            max={1000}
                            value={diameterMm}
                            onChange={(e) => setDiameterMm(Number(e.target.value))}
                          />
                        </label>
                        <label htmlFor="bottom-diameter-mm">
                          Bottom Diameter (mm)
                          <input
                            id="bottom-diameter-mm"
                            name="bottomDiameterMm"
                            type="number"
                            min={10}
                            max={1000}
                            value={bottomDiameterMm}
                            onChange={(e) => setBottomDiameterMm(Number(e.target.value))}
                          />
                        </label>
                        <label htmlFor="include-cap">
                          Cap / Lid
                          <select
                            id="include-cap"
                            name="includeCap"
                            value={includeCap ? "yes" : "no"}
                            onChange={(e) => setIncludeCap(e.target.value === "yes")}
                          >
                            <option value="yes">Include Cap</option>
                            <option value="no">Open / No Cap</option>
                          </select>
                        </label>
                      </>
                    ) : (
                      <label htmlFor="diameter-mm">
                        Diameter (mm)
                        <input
                          id="diameter-mm"
                          name="diameterMm"
                          type="number"
                          min={10}
                          max={1000}
                          value={diameterMm}
                          onChange={(e) => setDiameterMm(Number(e.target.value))}
                        />
                      </label>
                    )}
                    <label htmlFor="surface-roughness">
                      Surface Roughness (0.00 glossy – 1.00 matte)
                      <input
                        id="surface-roughness"
                        name="roughness"
                        type="number"
                        step="0.05"
                        min="0"
                        max="1"
                        value={roughness}
                        onChange={(e) => setRoughness(e.target.value)}
                      />
                    </label>
                    {preset === "custom" && (
                      <>
                        <label htmlFor="base-color">
                          Base Color
                          <input
                            id="base-color"
                            name="baseColor"
                            type="color"
                            style={{ height: 36, padding: 3 }}
                            value={baseColorHex}
                            onChange={(e) => setBaseColorHex(e.target.value)}
                          />
                        </label>
                        <label htmlFor="metallic-val">
                          Metallic (0.00 – 1.00)
                          <input
                            id="metallic-val"
                            name="metallic"
                            type="number"
                            step="0.05"
                            min="0"
                            max="1"
                            value={metallic}
                            onChange={(e) => setMetallic(e.target.value)}
                          />
                        </label>
                        <label htmlFor="transmission-val">
                          Glass Transmission (0.00 – 1.00)
                          <input
                            id="transmission-val"
                            name="transmission"
                            type="number"
                            step="0.05"
                            min="0"
                            max="1"
                            value={transmission}
                            onChange={(e) => setTransmission(e.target.value)}
                          />
                        </label>
                      </>
                    )}
                  </div>

                  <div className="step-footer">
                    <button className="secondary" onClick={() => setTab("capture")}>
                      ← Back to Capture
                    </button>
                    <button className="primary" disabled={Boolean(busyLabel)} onClick={handleGenerateModel}>
                      {busyLabel || "Generate Editable BLEND + GLB →"}
                    </button>
                  </div>
                </>
              )}
            </div>
          </>
        )}

        {tab === "model" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">03 · 3D Model Viewer</h1>
                <p className="page-sub">Inspect geometry & proportions. Blender master .blend preserves Subsurf modifier & studio PBR.</p>
              </div>
              <div className="row">
                <button className="secondary" onClick={() => setWireframe((w) => !w)}>
                  {wireframe ? "Solid" : "Wireframe"}
                </button>
                {activeRevision && (
                  <button className="primary" onClick={() => void handleOpenInBlender(activeRevision.id)}>
                    Open in Blender
                  </button>
                )}
              </div>
            </div>
            <ModelViewer glbUrl={glbUrl} wireframe={wireframe} />
            {activeRevQc.reference_qa?.available && (
              <div className="card-subtle">
                <div className="between">
                  <div className="row">
                    <strong style={{ fontSize: 12 }}>Visual Reference QA</strong>
                    <span className="status-chip">
                      <span
                        className={`dot ${
                          activeRevQc.reference_qa.verdict === "PASS" ? "ready" : "unavailable"
                        }`}
                      />
                      {activeRevQc.reference_qa.verdict}
                    </span>
                  </div>
                  <div className="row">
                    {activeRevQc.retopo_quad && <span className="tier-tag">Clean Quad Retopo</span>}
                    {activeRevQc.uv_unwrapped && <span className="tier-tag">Smart UV</span>}
                    {activeRevQc.cycles_baked && <span className="tier-tag">1024px Cycles Bake</span>}
                  </div>
                </div>
                <div className="row" style={{ marginTop: 10, gap: 18 }}>
                  <div>
                    <div className="engine-meta" style={{ marginTop: 0 }}>Silhouette IoU</div>
                    <strong>{Math.round((activeRevQc.reference_qa.silhouette_iou ?? 0) * 100)}%</strong>
                  </div>
                  <div>
                    <div className="engine-meta" style={{ marginTop: 0 }}>Visual SSIM</div>
                    <strong>{Math.round((activeRevQc.reference_qa.ssim ?? 0) * 100)}%</strong>
                  </div>
                  <div>
                    <div className="engine-meta" style={{ marginTop: 0 }}>Color Match</div>
                    <strong>{Math.round((activeRevQc.reference_qa.color_match ?? 0) * 100)}%</strong>
                  </div>
                </div>
                {activeRevQc.reference_qa.summary && (
                  <div className="engine-meta" style={{ marginTop: 8 }}>
                    {activeRevQc.reference_qa.summary}
                  </div>
                )}
              </div>
            )}
            {activeRevision && (
              <div className="card-subtle">
                <div className="between">
                  <div>
                    <strong style={{ fontSize: 12 }}>Send to Blender & Export Options</strong>
                    <div className="engine-meta" style={{ marginTop: 2 }}>
                      {blenderStatusMsg ||
                        "Open in Blender launches an editable working copy (with non-destructive Subsurf & Studio PBR) without modifying your committed revision."}
                    </div>
                  </div>
                  <div className="row">
                    <button className="primary" onClick={() => void handleOpenInBlender(activeRevision.id)}>
                      Open in Blender
                    </button>
                    <button className="secondary" onClick={() => void handleRevealInFinder(activeRevision.id)}>
                      Reveal in Finder
                    </button>
                    <a className="link-btn" href={`/api/v1/assets/${activeRevision.blend_asset_id}/content`}>
                      Download .BLEND
                    </a>
                    <a className="link-btn" href={`/api/v1/assets/${activeRevision.glb_asset_id}/content`}>
                      Download .GLB
                    </a>
                  </div>
                </div>
              </div>
            )}
            <div className="step-footer" style={{ borderTop: "none", marginTop: 4, paddingTop: 0 }}>
              <button className="secondary" onClick={() => setTab("reconstruct")}>
                ← Edit Dimensions
              </button>
              <button className="primary" disabled={!activeRevision} onClick={() => setTab("studio")}>
                Continue to 04 Studio Render →
              </button>
            </div>
          </>
        )}

        {tab === "studio" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">04 · Studio Render & Export</h1>
                <p className="page-sub">Render calibrated studio lighting with Blender Cycles, or jump straight to Layered PSD Mockup.</p>
              </div>
            </div>
            {blenderStatusMsg && (
              <div className="card-subtle">
                <div className="between">
                  <div>
                    <div className="row">
                      <span className="dot ready" />
                      <strong>Model 3D sudah dibuka di Blender</strong>
                    </div>
                    <div className="engine-meta" style={{ marginTop: 4 }}>
                      {blenderStatusMsg}
                    </div>
                  </div>
                  <div className="row">
                    <button
                      className="primary"
                      disabled={Boolean(busyLabel)}
                      onClick={() => {
                        setTab("mockup");
                        void handleGeneratePsd("layered_psd");
                      }}
                    >
                      Langsung Buat Layered PSD →
                    </button>
                    <button className="secondary" onClick={() => setTab("model")}>
                      Lihat 3D / Export .BLEND
                    </button>
                  </div>
                </div>
              </div>
            )}
            <div className="card">
              <div className="grid-2">
                <label htmlFor="studio-preset">
                  Lighting Preset
                  <select
                    id="studio-preset"
                    name="studioPreset"
                    value={studioPreset}
                    onChange={(e) => setStudioPreset(e.target.value)}
                  >
                    <option value="studio_softbox">Studio Softbox</option>
                    <option value="white_seamless">White Seamless</option>
                    <option value="dramatic_rim">Dramatic Rim</option>
                    <option value="transparent">Transparent Alpha</option>
                  </select>
                </label>
                <label htmlFor="camera-angle">
                  Camera Angle
                  <select
                    id="camera-angle"
                    name="cameraAngle"
                    value={cameraAngle}
                    onChange={(e) => setCameraAngle(e.target.value)}
                  >
                    <option value="three_quarter">3/4 Hero</option>
                    <option value="front">Front</option>
                    <option value="side">Side</option>
                    <option value="top">Top</option>
                  </select>
                </label>
              </div>
              {activeProject?.renders[0]?.beauty_asset_id && (
                <div style={{ marginTop: 18 }}>
                  <img
                    className="preview-img"
                    src={`/api/v1/assets/${activeProject.renders[0].beauty_asset_id}/content`}
                    alt="Latest studio render"
                  />
                </div>
              )}
              <div className="step-footer">
                <button
                  className="primary"
                  disabled={!activeProject?.active_model_revision_id || Boolean(busyLabel)}
                  onClick={handleRenderStudio}
                >
                  {busyLabel || "Render Studio PNG"}
                </button>
                <button
                  className={
                    activeProject?.renders.length || activeProject?.assets.some((a) => a.kind === "render")
                      ? "primary"
                      : "secondary"
                  }
                  disabled={!activeProject?.renders.length && !activeProject?.assets.some((a) => a.kind === "render")}
                  onClick={() => setTab("mockup")}
                >
                  Continue to 05 Mockup PSD →
                </button>
              </div>
            </div>
          </>
        )}

        {tab === "mockup" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">05 · Mockup PSD</h1>
                <p className="page-sub">Independently validated layered PSD + reusable recipe JSON.</p>
              </div>
              <div className="row">
                <button
                  className="primary"
                  disabled={!activeProject || Boolean(busyLabel)}
                  onClick={() => void handleGeneratePsd("layered_psd")}
                >
                  {busyLabel || "Generate Layered PSD"}
                </button>
                <button
                  className="secondary"
                  disabled={!activeProject || Boolean(busyLabel)}
                  onClick={() => void handleGeneratePsd("native_smart_object")}
                >
                  Native Smart Object (P1)
                </button>
              </div>
            </div>
            {activeProject?.mockups.map((m) => (
              <div key={m.id} className="card">
                <div className="between" style={{ marginBottom: 12 }}>
                  <div className="row">
                    <span className="dot ready" />
                    <strong>{m.fidelity_actual}</strong>
                  </div>
                  <div className="row">
                    {m.psd_asset_id && (
                      <a className="link-btn" href={`/api/v1/assets/${m.psd_asset_id}/content`}>
                        Download mockup.psd
                      </a>
                    )}
                    {m.recipe_asset_id && (
                      <a className="link-btn" href={`/api/v1/assets/${m.recipe_asset_id}/content`}>
                        Download recipe.json
                      </a>
                    )}
                  </div>
                </div>
                {m.preview_asset_id && (
                  <img
                    className="preview-img"
                    src={`/api/v1/assets/${m.preview_asset_id}/content`}
                    alt="Validated PSD composite preview"
                  />
                )}
              </div>
            ))}
          </>
        )}

        {tab === "engines" && (
          <>
            <div className="page-header">
              <div>
                <h1 className="page-title">Local Engines</h1>
                <p className="page-sub">
                  {readyCount} of {totalEngines} engines active on {caps?.host.os} {caps?.host.arch} · Zero cloud fallback
                </p>
              </div>
              <button
                className="secondary"
                onClick={async () => {
                  const fresh = await api.getCapabilities();
                  setCaps(fresh);
                }}
              >
                Re-Probe Engines
              </button>
            </div>

            <div className="grid-2">
              {caps?.engines.map((e) => (
                <div key={e.id} className="card-subtle">
                  <div className="between">
                    <strong>{e.display_name || e.id}</strong>
                    <span className="status-chip">
                      <span className={`dot ${e.availability}`} />
                      {statusLabel(e.availability)}
                    </span>
                  </div>
                  <div className="row" style={{ marginTop: 6 }}>
                    {e.tier && <span className="tier-tag">{e.tier}</span>}
                    <span className="engine-meta" style={{ marginTop: 0 }}>
                      {e.provider} · {e.version}
                    </span>
                  </div>
                  {e.reason_message && <div className="engine-note">{e.reason_message}</div>}
                </div>
              ))}
            </div>

            {engineCfg && (
              <div className="card">
                <div className="between" style={{ marginBottom: 12 }}>
                  <div>
                    <h3 style={{ margin: 0 }}>Engine Configuration</h3>
                    <div className="engine-meta">Configure local binary paths, AI compute profile, and Blender MCP loopback port.</div>
                  </div>
                  <button className="primary" onClick={handleSaveEngineSettings}>
                    Save & Re-Probe
                  </button>
                </div>
                {settingsSavedMsg && (
                  <div className="status-chip" style={{ marginBottom: 12, color: "var(--ok)" }}>
                    <span className="dot ready" />
                    {settingsSavedMsg}
                  </div>
                )}
                <div className="grid-2">
                  <label htmlFor="cfg-blender">
                    Blender Executable Path
                    <input
                      id="cfg-blender"
                      name="blenderBin"
                      value={engineCfg.blender_bin}
                      onChange={(e) => setEngineCfg({ ...engineCfg, blender_bin: e.target.value })}
                    />
                  </label>
                  <label htmlFor="cfg-colmap">
                    COLMAP Binary Path (Photogrammetry)
                    <input
                      id="cfg-colmap"
                      name="colmapBin"
                      value={engineCfg.colmap_bin}
                      onChange={(e) => setEngineCfg({ ...engineCfg, colmap_bin: e.target.value })}
                    />
                  </label>
                  <label htmlFor="cfg-llama">
                    llama-server Binary Path
                    <input
                      id="cfg-llama"
                      name="llamaServerBin"
                      value={engineCfg.llama_server_bin}
                      onChange={(e) => setEngineCfg({ ...engineCfg, llama_server_bin: e.target.value })}
                    />
                  </label>
                  <label htmlFor="cfg-compute">
                    Local AI Compute Mode
                    <select
                      id="cfg-compute"
                      name="llamaComputeMode"
                      value={engineCfg.llama_compute_mode}
                      onChange={(e) =>
                        setEngineCfg({ ...engineCfg, llama_compute_mode: e.target.value as "auto" | "cpu_only" })
                      }
                    >
                      <option value="auto">Auto (Apple Silicon Metal → CPU fallback)</option>
                      <option value="cpu_only">CPU Only (Safe Mode)</option>
                    </select>
                  </label>
                  <label htmlFor="cfg-vlm-model">
                    Qwen3-VL GGUF Model Path
                    <input
                      id="cfg-vlm-model"
                      name="vlmModelPath"
                      value={engineCfg.vlm_model_path}
                      onChange={(e) => setEngineCfg({ ...engineCfg, vlm_model_path: e.target.value })}
                    />
                  </label>
                  <label htmlFor="cfg-vlm-mmproj">
                    Matched mmproj Projector Path
                    <input
                      id="cfg-vlm-mmproj"
                      name="vlmMmprojPath"
                      value={engineCfg.vlm_mmproj_path}
                      onChange={(e) => setEngineCfg({ ...engineCfg, vlm_mmproj_path: e.target.value })}
                    />
                  </label>
                  <label htmlFor="cfg-mcp-port">
                    Official Blender Lab MCP Port (127.0.0.1 loopback)
                    <input
                      id="cfg-mcp-port"
                      name="mcpPort"
                      type="number"
                      min={1024}
                      max={65535}
                      value={engineCfg.mcp_port}
                      onChange={(e) => setEngineCfg({ ...engineCfg, mcp_port: Number(e.target.value) })}
                    />
                  </label>
                </div>
              </div>
            )}

            <div className="card">
              <div className="between">
                <div>
                  <h3 style={{ margin: 0 }}>Adobe Photoshop UXP Bridge Pairing (Optional P1)</h3>
                  <div className="engine-meta">
                    Generate a one-time in-memory pairing code to connect the FORMA UXP panel inside licensed Adobe Photoshop.
                  </div>
                </div>
                <div className="row">
                  <button className="primary" onClick={handlePairUxp}>
                    Generate Pairing Code
                  </button>
                  {(uxpToken || engineCfg?.uxp_pairing_active) && (
                    <button className="secondary" onClick={handleRevokeUxp}>
                      Revoke
                    </button>
                  )}
                </div>
              </div>
              {uxpToken && (
                <div className="engine-note">
                  One-time Pairing Code: <code>{uxpToken}</code> · Scope: <code>inspect_template</code>,{" "}
                  <code>replace_artwork</code>, <code>save_copy</code>
                </div>
              )}
            </div>
          </>
        )}
      </main>

      <aside className="inspector">
        <div>
          <div className="between" style={{ marginBottom: 10 }}>
            <span className="nav-section" style={{ padding: 0 }}>
              Assistant
            </span>
            <span className="tier-tag">Local</span>
          </div>
          <div className="chat-feed">
            {chatLog.length === 0 && (
              <div className="chat-msg" style={{ color: "var(--text-secondary)" }}>
                Ask in Indonesian or English (e.g. &quot;buat tutup lebih pendek&quot; or &quot;ubah material jadi matte&quot;).
              </div>
            )}
            {chatLog.map((m, i) => (
              <div key={i} className={`chat-msg ${m.role}`}>
                <div className="chat-role">{m.role}</div>
                <div>{m.text}</div>
              </div>
            ))}
          </div>
          <div className="row">
            <input
              id="assistant-input"
              name="assistantInput"
              style={{ flex: 1 }}
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleChatSend();
              }}
              placeholder="Message local assistant..."
              disabled={!activeProject}
            />
            <button className="primary" disabled={!activeProject} onClick={handleChatSend}>
              Send
            </button>
          </div>
        </div>

        {activeProject && (
          <div style={{ borderTop: "1px solid var(--border)", paddingTop: 14 }}>
            <div className="nav-section" style={{ padding: "0 0 8px" }}>
              Revisions ({activeProject.revisions.length})
            </div>
            {activeProject.revisions.map((r) => (
              <div key={r.id} className="between" style={{ padding: "6px 0", fontSize: 12, color: "var(--text-secondary)" }}>
                <code>{r.id.slice(0, 8)}</code>
                <span className="tier-tag">{r.engine_id}</span>
              </div>
            ))}
          </div>
        )}
      </aside>

      <footer className="statusbar">
        <div>
          {busyLabel ||
            (activeJob ? `${activeJob.type} · ${activeJob.state} (${activeJob.progress?.stage || "idle"})` : "Ready")}
        </div>
        <div>127.0.0.1 loopback · Offline mode</div>
      </footer>

      {busyLabel && (
        <div className="loading-overlay" role="status" aria-live="polite" aria-busy="true">
          <div className="loading-card">
            <div className="spinner" aria-hidden="true" />
            <h3 className="loading-title">{busyLabel}</h3>
            <p className="loading-sub">
              {activeJob?.progress?.message || "Processing locally on Apple Silicon (Blender / Offline Engine)..."}
            </p>
            <div className="loading-meta">
              {activeJob ? `Stage: ${activeJob.progress?.stage || activeJob.state} · ` : ""}
              Elapsed: {String(Math.floor(busySeconds / 60)).padStart(2, "0")}:
              {String(busySeconds % 60).padStart(2, "0")}
            </div>
            {activeJob && ["queued", "running"].includes(activeJob.state) && (
              <button
                className="secondary"
                style={{ marginTop: 4 }}
                onClick={() => void api.cancelJob(activeJob.id)}
              >
                Cancel Job
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
