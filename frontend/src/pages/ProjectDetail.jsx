import { useEffect, useState, useRef } from "react";
import { useParams, useNavigate, Link } from "react-router-dom";
import { api, fileUrl } from "@/lib/api";
import Navbar from "@/components/Navbar";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { sourceLabel } from "@/lib/autolabel";
import { renameClass } from "@/lib/renameClass";
import { CLASSES, IMPORT_DATASET, DUPLICATES, DATASET_DELETE, DATASET_EXPORT } from "@/constants/testIds";
import { countApproved } from "@/lib/deleteSelection";
import {
  AlertDialog, AlertDialogContent, AlertDialogHeader, AlertDialogTitle, AlertDialogDescription, AlertDialogFooter, AlertDialogCancel,
} from "@/components/ui/alert-dialog";
import ImportDatasetDialog from "@/components/ImportDatasetDialog";
import DuplicatesDialog from "@/components/DuplicatesDialog";
import { Upload, Sparkles, ImageIcon, GitBranch, Rocket, CheckCircle2, Trash2, Video, Film, Loader2, XCircle, Clock, Send, UserPlus, Activity as ActivityIcon, Settings, TrendingUp, Pencil, PackagePlus, Lock, Copy, Download } from "lucide-react";
import { Tabs, TabsList, TabsTrigger, TabsContent } from "@/components/ui/tabs";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatDateTime } from "@/lib/utils";
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from "@/components/ui/select";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger, DialogFooter,
} from "@/components/ui/dialog";

// Largest number of approved images the server puts in one export zip (keep in sync with MAX_ZIP_EXPORT_IMAGES in backend/.env).
const MAX_EXPORT_PART = 20000;

export default function ProjectDetail() {
  const { pid } = useParams();
  const navigate = useNavigate();
  const [project, setProject] = useState(null);
  const [images, setImages] = useState([]);
  const [imgTotal, setImgTotal] = useState(0); // matching images on the server (the grid only holds the loaded pages)
  const [counts, setCounts] = useState({ total: 0, unlabeled: 0, by_status: {}, by_assignee: {} });
  const [loadingMore, setLoadingMore] = useState(false);
  const [approvalList, setApprovalList] = useState(null);
  const [filterIds, setFilterIds] = useState(null); // [{id, review_status}] for every image matching the filters, fetched on demand
  const [videos, setVideos] = useState([]);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [processingVideo, setProcessingVideo] = useState(false);
  const [deleteIds, setDeleteIds] = useState(null); // ids waiting for delete confirmation
  const [alsoApproved, setAlsoApproved] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [videoInterval, setVideoInterval] = useState(30);
  const [videoIntervalMode, setVideoIntervalMode] = useState("frames"); // "frames" | "seconds"
  const [bulkClassText, setBulkClassText] = useState("");
  const [renaming, setRenaming] = useState(null); // { from, value }
  const [bulkClassOpen, setBulkClassOpen] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");
  const [assigneeFilter, setAssigneeFilter] = useState("all");
  const [batchJob, setBatchJob] = useState(null);
  // Team assignment state
  const [members, setMembers] = useState([]);
  const [assignments, setAssignments] = useState([]);
  const [myRole, setMyRole] = useState(null);
  // Bulk-select state
  const [selectedIds, setSelectedIds] = useState(new Set());
  // Anchor for shift+click range selection (the last image clicked).
  const lastSelectedIdRef = useRef(null);
  const [bulkOpen, setBulkOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [exportFormat, setExportFormat] = useState("yolo");
  const [exporting, setExporting] = useState(false);
  const [exportProgress, setExportProgress] = useState("");
  // Export scope: all | selected | range | unexported. approvedList is every approved image, newest first.
  const [exportScope, setExportScope] = useState("all");
  const [rangeFrom, setRangeFrom] = useState("1");
  const [rangeTo, setRangeTo] = useState("5000");
  const [unexportedLimit, setUnexportedLimit] = useState("5000");
  const [approvedList, setApprovedList] = useState(null);
  const [dateFrom, setDateFrom] = useState(""); // YYYY-MM-DD, filters by upload date (inclusive)
  const [dateTo, setDateTo] = useState("");
  const [approveInfo, setApproveInfo] = useState(null); // { submitted, total } while the bulk-approve confirm is open
  const [approving, setApproving] = useState(false);
  const [bulkUser, setBulkUser] = useState("");
  const [bulkMode, setBulkMode] = useState("single"); // "single" | "split"
  const [bulkFor, setBulkFor] = useState("annotate"); // "annotate" | "review"
  const [bulkSplitUsers, setBulkSplitUsers] = useState([]);
  const [bulkPriority, setBulkPriority] = useState("");
  const [bulkNotes, setBulkNotes] = useState("");
  // Assign project dialog
  const [assignProjectOpen, setAssignProjectOpen] = useState(false);
  const [assignUserIds, setAssignUserIds] = useState(new Set());
  // Settings dialog
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [batchOpen, setBatchOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [dupesOpen, setDupesOpen] = useState(false);
  const [settings, setSettings] = useState({ confidence_threshold: 0.4, fallback_to_gemini: false, min_boxes_threshold: 1, show_confidence: true, gemini_restrict_to_classes: true, gemini_allowed_classes: null });
  const [alQueue, setAlQueue] = useState(null);
  const [alLoading, setAlLoading] = useState(false);
  const fileInputRef = useRef(null);
  const videoInputRef = useRef(null);

  const filterParams = () => ({
    status: statusFilter === "all" ? undefined : statusFilter,
    assignee: assigneeFilter === "all" ? undefined : assigneeFilter,
  });
  const fetchImagePage = async (skip) => {
    const res = await api.get(`/projects/${pid}/images`, { params: { ...filterParams(), skip, limit: 200 } });
    return { rows: res.data, total: parseInt(res.headers["x-total-count"] || "0", 10) };
  };
  const loadMoreImages = async () => {
    setLoadingMore(true);
    try {
      const { rows, total } = await fetchImagePage(images.length);
      setImages((cur) => [...cur, ...rows]);
      setImgTotal(total);
    } catch (e) {
      toast.error("Failed to load more images");
    } finally {
      setLoadingMore(false);
    }
  };
  const fetchFilterIds = async () => {
    if (filterIds) return filterIds;
    const { data } = await api.get(`/projects/${pid}/images/ids`, { params: filterParams() });
    setFilterIds(data);
    return data;
  };

  const load = async () => {
    try {
      const [pRes, page, cRes, vRes] = await Promise.all([
        api.get(`/projects/${pid}`),
        fetchImagePage(0),
        api.get(`/projects/${pid}/images/counts`),
        api.get(`/projects/${pid}/videos`),
      ]);
      setProject(pRes.data);
      setImages(page.rows);
      setImgTotal(page.total);
      setCounts(cRes.data);
      setFilterIds(null);
      setVideos(vRes.data);
      if (pRes.data.settings) setSettings(pRes.data.settings);
      // Load team members + project assignments if project has a team
      if (pRes.data.team_id) {
        try {
          const [t, a, teams] = await Promise.all([
            api.get(`/teams/${pRes.data.team_id}`),
            api.get(`/projects/${pid}/assignments`),
            api.get("/teams"),
          ]);
          setMembers((t.data.members || []).filter((m) => m.status === "active"));
          setAssignments(a.data);
          const myTeam = teams.data.find((x) => x.id === pRes.data.team_id);
          setMyRole(myTeam ? myTeam.role : null);
        } catch (err) { console.debug("team assignments load failed", err); }
      }
    } catch (e) {
      toast.error("Failed to load project");
      navigate("/dashboard");
    } finally {
      setLoading(false);
    }
  };

  const canManage = myRole === "owner" || myRole === "admin";
  const assigneeCount = (uid) => counts.by_assignee[uid] || 0;
  const assigneeName = (uid) => members.find((m) => m.user_id === uid)?.name;

  useEffect(() => { load(); /* eslint-disable-next-line */ }, [pid]);

  // Filters are applied by the server: refetch the first page when they change (selection is kept).
  const firstFilterRun = useRef(true);
  useEffect(() => {
    if (firstFilterRun.current) { firstFilterRun.current = false; return; }
    (async () => {
      try {
        const { rows, total } = await fetchImagePage(0);
        setImages(rows);
        setImgTotal(total);
        setFilterIds(null);
      } catch (e) { toast.error("Failed to load images"); }
    })();
    // eslint-disable-next-line
  }, [statusFilter, assigneeFilter]);

  // Poll video statuses if any are processing
  useEffect(() => {
    const processing = videos.some((v) => v.status === "processing" || v.status === "queued");
    if (!processing) return;
    // Poll only video status; reload everything once processing finishes
    // (new frames show up as images).
    const iv = setInterval(async () => {
      try {
        const { data } = await api.get(`/projects/${pid}/videos`);
        setVideos(data);
        if (!data.some((v) => v.status === "processing" || v.status === "queued")) load();
      } catch (err) { console.debug("video poll failed", err); }
    }, 3000);
    return () => clearInterval(iv);
    // eslint-disable-next-line
  }, [videos]);

  const uploadVideo = async (file) => {
    if (!file) return;
    setUploading(true);
    const fd = new FormData();
    fd.append("file", file);
    try {
      await api.post(`/projects/${pid}/videos`, fd, { headers: { "Content-Type": "multipart/form-data" } });
      toast.success("Video uploaded. Choose extraction settings, then process.");
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Video upload failed");
    } finally {
      setUploading(false);
      if (videoInputRef.current) videoInputRef.current.value = "";
    }
  };

  // First uploaded-but-unprocessed video drives the settings/preview card
  const pendingVideo = videos.find((v) => v.status === "ready");
  const pendingFps = pendingVideo?.fps || 30;
  const pendingTotal = pendingVideo?.total_frames || 0;
  const resolvedInterval = videoIntervalMode === "seconds"
    ? Math.max(1, Math.round(videoInterval * pendingFps))
    : Math.max(1, Math.floor(videoInterval) || 1);
  const estimatedFrames = pendingTotal > 0 ? Math.ceil(pendingTotal / resolvedInterval) : 0;

  const processVideo = async () => {
    if (!pendingVideo) return;
    setProcessingVideo(true);
    const fd = new FormData();
    if (videoIntervalMode === "seconds") {
      fd.append("interval_seconds", String(videoInterval));
      fd.append("interval_frames", "30");
    } else {
      fd.append("interval_frames", String(resolvedInterval));
      fd.append("interval_seconds", "0");
    }
    try {
      await api.post(`/videos/${pendingVideo.id}/process`, fd, { headers: { "Content-Type": "multipart/form-data" } });
      toast.success("Video queued for frame extraction");
      await load();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Could not start processing");
    } finally {
      setProcessingVideo(false);
    }
  };

  const addBulkClasses = async () => {
    if (!bulkClassText.trim()) return;
    try {
      const { data } = await api.post(`/projects/${pid}/classes/bulk`, { text: bulkClassText });
      setProject({ ...project, classes: data.classes });
      toast.success(`Added ${data.added.length} class${data.added.length !== 1 ? "es" : ""}`);
      setBulkClassText("");
      setBulkClassOpen(false);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to add classes");
    }
  };

  const submitRename = async () => {
    if (!renaming) return;
    const { from, value } = renaming;
    setRenaming(null);
    const res = await renameClass(pid, from, value, project.classes);
    if (res) setProject((p) => (p ? { ...p, classes: res.classes } : p));
  };

  const removeClass = (label) => {
    if (!window.confirm(`Remove class "${label}"?\nExisting annotations with this label are kept but the class won't appear in the picker.`)) return;
    // Optimistic + background: don't block the chip on the round trip, so
    // removing several classes in a row (clicking through multiple chips)
    // feels instant instead of waiting out this backend's per-request
    // latency on every single one. Functional setProject updates throughout
    // so rapid clicks on different chips don't stomp each other via a stale
    // `project` closure.
    // Remember the position so a failed delete restores the label where it was (class order is the class index).
    const oldIndex = project.classes.indexOf(label);
    setProject((p) => (p ? { ...p, classes: p.classes.filter((c) => c !== label) } : p));
    api.delete(`/projects/${pid}/classes/${encodeURIComponent(label)}`)
      .then(({ data }) => setProject((p) => (p ? { ...p, classes: data.classes } : p)))
      .catch((e) => {
        setProject((p) => {
          if (!p || p.classes.includes(label)) return p;
          const restored = [...p.classes];
          restored.splice(Math.min(Math.max(oldIndex, 0), restored.length), 0, label);
          return { ...p, classes: restored };
        });
        toast.error(e.response?.data?.detail || `Failed to remove class "${label}"`);
      });
  };

  const deleteVideo = async (id) => {
    if (!window.confirm("Delete this video? Extracted frames will be kept.")) return;
    try {
      await api.delete(`/videos/${id}`);
      toast.success("Deleted");
      load();
    } catch { toast.error("Delete failed"); }
  };

  const unlabeledCount = counts.unlabeled;

  const openBatchLabel = () => {
    if (unlabeledCount === 0) return toast.info("All images are already labeled");
    setBatchOpen(true);
  };

  const startBatchLabel = async () => {
    try {
      // Persist the settings shown in the dialog so the job uses exactly these.
      const saved = await api.patch(`/projects/${pid}/settings`, settings);
      setSettings(saved.data.settings);
      setBatchOpen(false);
      const { data } = await api.post(`/projects/${pid}/batch-auto-label`, { only_unlabeled: true });
      toast.success(`Batch job started: ${data.total} images queued`);
      setBatchJob(data);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Batch failed");
    }
  };

  const loadALQueue = async () => {
    setAlLoading(true);
    try {
      const { data } = await api.get(`/projects/${pid}/active-learning-queue?limit=30`);
      setAlQueue(data);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Failed to load queue");
    } finally {
      setAlLoading(false);
    }
  };

  // Poll batch job status
  useEffect(() => {
    if (!batchJob || batchJob.status === "completed") return;
    const iv = setInterval(async () => {
      try {
        const { data } = await api.get(`/batch-jobs/${batchJob.id}`);
        setBatchJob(data);
        if (data.status === "completed") {
          toast.success(`Batch complete · ${data.labeled}/${data.total} labeled`);
          load();
        }
      } catch (err) { console.debug("batch job poll failed", err); }
    }, 1000);
    return () => clearInterval(iv);
    // eslint-disable-next-line
  }, [batchJob?.id, batchJob?.status]);

  const saveSettings = async () => {
    try {
      const { data } = await api.patch(`/projects/${pid}/settings`, settings);
      setSettings(data.settings);
      toast.success("Settings saved");
      setSettingsOpen(false);
    } catch (e) {
      toast.error(e.response?.data?.detail || "Save failed");
    }
  };

  // gemini_allowed_classes: null = not yet customized (treat as "all classes
  // allowed"); toggling any one class materializes that into a real list.
  const toggleGeminiClass = (label) => {
    const current = settings.gemini_allowed_classes ?? project.classes;
    const next = current.includes(label) ? current.filter((c) => c !== label) : [...current, label];
    setSettings({ ...settings, gemini_allowed_classes: next });
  };

  const upload = async (files) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    let ok = 0, fail = 0;
    const duplicates = []; // files whose bytes are already in this project
    const send = async (f, force) => {
      const fd = new FormData();
      fd.append("file", f);
      await api.post(`/projects/${pid}/images${force ? "?force=true" : ""}`, fd, { headers: { "Content-Type": "multipart/form-data" } });
    };
    for (const f of files) {
      try {
        await send(f, false);
        ok++;
      } catch (e) {
        const d = e.response?.data?.detail;
        if (e.response?.status === 409 && d?.duplicate_of) duplicates.push({ file: f, of: d.filename });
        else fail++;
      }
    }
    if (duplicates.length) {
      const shown = duplicates.slice(0, 8).map((d) => `- ${d.file.name} (same as ${d.of})`).join("\n");
      const more = duplicates.length > 8 ? `\n...and ${duplicates.length - 8} more` : "";
      if (window.confirm(`${duplicates.length} file(s) are already in this project:\n${shown}${more}\n\nUpload them again anyway?`)) {
        for (const d of duplicates) {
          try { await send(d.file, true); ok++; } catch (e) { fail++; }
        }
      } else {
        toast.info(`Skipped ${duplicates.length} duplicate${duplicates.length > 1 ? "s" : ""}`);
      }
    }
    setUploading(false);
    if (ok) toast.success(`${ok} image${ok > 1 ? "s" : ""} uploaded`);
    if (fail) toast.error(`${fail} failed`);
    load();
  };

  const onDrop = (e) => {
    e.preventDefault();
    upload(Array.from(e.dataTransfer.files).filter(f => f.type.startsWith("image/")));
  };

  // File-manager style selection: shift = range from the anchor (in the
  // visible, filtered order), ctrl/cmd or plain checkbox click = toggle one.
  const handleSelectClick = (e, img, filtered) => {
    const anchorIdx = e.shiftKey && lastSelectedIdRef.current
      ? filtered.findIndex((i) => i.id === lastSelectedIdRef.current)
      : -1;
    const next = new Set(selectedIds);
    if (anchorIdx >= 0) {
      e.preventDefault();
      window.getSelection()?.removeAllRanges();
      const clickedIdx = filtered.findIndex((i) => i.id === img.id);
      const [from, to] = anchorIdx < clickedIdx ? [anchorIdx, clickedIdx] : [clickedIdx, anchorIdx];
      for (let k = from; k <= to; k++) next.add(filtered[k].id);
    } else {
      if (next.has(img.id)) next.delete(img.id); else next.add(img.id);
      lastSelectedIdRef.current = img.id;
    }
    setSelectedIds(next);
  };

  // Load approved ids (newest first, with exported_at) whenever the export dialog opens, for scope counts.
  useEffect(() => {
    if (!exportOpen) return;
    setExportScope(selectedIds.size > 0 ? "selected" : "all");
    setDateFrom(""); setDateTo("");
    // eslint-disable-next-line
  }, [exportOpen]);
  // Reload when the dialog opens or the date filter changes (the date filter narrows every scope).
  useEffect(() => {
    if (!exportOpen) return;
    let stale = false;
    setApprovedList(null);
    const params = { status: "approved", sort: "created_desc", ...(dateFrom && { date_from: dateFrom }), ...(dateTo && { date_to: dateTo }) };
    api.get(`/projects/${pid}/images/ids`, { params })
      .then((r) => { if (!stale) setApprovedList(r.data); }).catch(() => { if (!stale) setApprovedList([]); });
    return () => { stale = true; };
    // eslint-disable-next-line
  }, [exportOpen, dateFrom, dateTo]);

  // Ids the current scope would export (null while loading).
  const scopedIds = () => {
    if (!approvedList) return null;
    if (exportScope === "selected") return approvedList.filter((i) => selectedIds.has(i.id)).map((i) => i.id);
    if (exportScope === "range") {
      const from = Math.max(1, parseInt(rangeFrom, 10) || 1), to = parseInt(rangeTo, 10) || approvedList.length;
      return approvedList.slice(from - 1, Math.max(from - 1, to)).map((i) => i.id);
    }
    if (exportScope === "unexported") {
      const left = approvedList.filter((i) => !i.exported_at);
      const n = parseInt(unexportedLimit, 10);
      return (n > 0 ? left.slice(0, n) : left).map((i) => i.id);
    }
    return approvedList.map((i) => i.id);
  };
  const scopeCount = scopedIds()?.length;
  const exportedCount = approvedList ? approvedList.filter((i) => i.exported_at).length : 0;

  // Zip of the chosen scope (all approved / selected / a range / not yet exported) with their annotations
  const runExport = async () => {
    setExporting(true);
    try {
      const save = (res, name) => {
        const url = URL.createObjectURL(res.data);
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        a.click();
        URL.revokeObjectURL(url);
      };
      // Approved ids to export: the selection, or every approved image in the project.
      let approvedIds = null;
      if (exportFormat !== "split") {
        approvedIds = scopedIds();
        if (!approvedIds) { toast.error("Still loading images, try again"); return; }
        if (!approvedIds.length) { toast.error("No approved images in this scope"); return; }
      }
      if (approvedIds && approvedIds.length > MAX_EXPORT_PART) {
        // Too big for one zip: download equal parts. All parts share the top-level "dataset/" folder
        // and image-id file names, so extracting them into the same place merges into one dataset.
        const parts = Math.ceil(approvedIds.length / MAX_EXPORT_PART);
        const size = Math.ceil(approvedIds.length / parts);
        let idOffset = 0, annOffset = 0, skipped = 0;
        for (let p = 1; p <= parts; p++) {
          setExportProgress(`Exporting part ${p} of ${parts}...`);
          const res = await api.post(`/projects/${pid}/export`, {
            format: exportFormat, image_ids: approvedIds.slice((p - 1) * size, p * size),
            part: p, total_parts: parts, id_offset: idOffset, ann_offset: annOffset,
          }, { responseType: "blob" });
          save(res, `${project.name}_${exportFormat}_part${p}of${parts}.zip`);
          idOffset += parseInt(res.headers["x-exported-count"] || "0", 10);
          annOffset += parseInt(res.headers["x-annotation-count"] || "0", 10);
          skipped += parseInt(res.headers["x-skipped-not-approved"] || "0", 10);
        }
        toast.success(`Downloaded ${parts} zips. Extract them all into the same folder and they merge into one dataset folder.${skipped ? ` ${skipped} not approved and skipped.` : ""}`);
      } else {
        const res = approvedIds
          ? await api.post(`/projects/${pid}/export`, { format: exportFormat, image_ids: approvedIds }, { responseType: "blob" })
          : await api.get(`/projects/${pid}/export`, { params: { format: exportFormat }, responseType: "blob" });
        save(res, `${project.name}_${exportFormat}.zip`);
        const skipped = parseInt(res.headers["x-skipped-not-approved"] || "0", 10);
        toast.success(skipped ? `Exported. ${skipped} selected image${skipped !== 1 ? "s were" : " was"} not approved and skipped` : "Exported");
      }
      setExportOpen(false);
    } catch (e) {
      let detail = "Export failed";
      try { detail = JSON.parse(await e.response.data.text()).detail || detail; } catch { /* keep default */ }
      toast.error(detail);
    } finally {
      setExporting(false);
      setExportProgress("");
    }
  };

  const canReview = canManage || myRole === "reviewer";
  const openBulkApprove = async (decision = "approve") => {
    try {
      const known = new Map((await api.get(`/projects/${pid}/images/ids`)).data.map((i) => [i.id, i.review_status]));
      const submitted = [...selectedIds].filter((id) => known.get(id) === "submitted").length;
      if (submitted === 0) return toast.info("None of the selected images are in review");
      setApproveInfo({ submitted, total: selectedIds.size, decision });
    } catch (e) { toast.error("Could not check the selection"); }
  };
  const confirmBulkApprove = async () => {
    setApproving(true);
    const decision = approveInfo?.decision || "approve";
    try {
      const { data } = await api.post(`/projects/${pid}/images/bulk-review`, { image_ids: [...selectedIds], decision });
      const skipped = [
        data.skipped_not_submitted && `${data.skipped_not_submitted} not in review`,
        data.skipped_other_reviewer && `${data.skipped_other_reviewer} assigned to another reviewer`,
        data.skipped_own && `${data.skipped_own} are your own`,
      ].filter(Boolean);
      toast.success(`${data.approved ?? data.rejected} ${decision === "reject" ? "rejected" : "approved"}${skipped.length ? ` (${skipped.join(", ")} skipped)` : ""}`);
      setApproveInfo(null);
      setSelectedIds(new Set());
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || `Bulk ${decision} failed`);
    } finally {
      setApproving(false);
    }
  };

  const askDelete = (ids, e) => {
    e?.stopPropagation();
    setAlsoApproved(false);
    setDeleteIds(ids);
    // Approved status of ids that aren't in the loaded pages comes from the full id list.
    api.get(`/projects/${pid}/images/ids`).then((r) => setApprovalList(r.data)).catch(() => {});
  };

  const confirmDelete = async () => {
    setDeleting(true);
    try {
      const { data } = await api.post(`/projects/${pid}/images/bulk-delete`, { image_ids: deleteIds, include_approved: alsoApproved });
      toast.success(`Deleted ${data.deleted} image${data.deleted === 1 ? "" : "s"}${data.skipped_approved ? ` (${data.skipped_approved} approved kept)` : ""}`);
      setSelectedIds(new Set());
      setDeleteIds(null);
      load();
    } catch (e) {
      toast.error(e.response?.data?.detail || "Delete failed");
    } finally {
      setDeleting(false);
    }
  };

  if (loading || !project) {
    return (
      <div className="min-h-screen bg-background">
        <Navbar />
        <div className="max-w-[1600px] mx-auto px-6 py-16 text-muted-foreground text-sm">Loading project...</div>
      </div>
    );
  }

  const progress = project.image_count ? Math.round((project.annotated_count / project.image_count) * 100) : 0;

  return (
    <div className="min-h-screen bg-background">
      <Navbar crumbs={[{ label: "Projects", to: "/dashboard" }, { label: project.name }]} />

      <main className="max-w-[1600px] mx-auto px-6 py-12">
        {/* Header */}
        <div className="flex flex-wrap items-end justify-between gap-6 mb-10">
          <div>
            <div className="text-[10px] uppercase tracking-[0.3em] text-primary mb-3">
              // {project.task_type.replace("_", " ")}
            </div>
            <h1 className="font-heading text-3xl md:text-4xl font-bold tracking-tight mb-2">{project.name}</h1>
            <p className="text-sm text-muted-foreground max-w-2xl">{project.description || "No description"}</p>
            {project.created_at && (
              <p className="text-[11px] text-muted-foreground mt-1" data-testid="project-created-at">Created {formatDateTime(project.created_at)}</p>
            )}
          </div>

          <div className="flex items-center gap-3">
            {canManage && members.length > 0 && (
              <Dialog open={assignProjectOpen} onOpenChange={setAssignProjectOpen}>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
                    data-testid="assign-project-btn"
                  >
                    <UserPlus className="w-4 h-4 mr-2" /> Assign Project ({assignments.length})
                  </Button>
                </DialogTrigger>
                <DialogContent className="bg-[#121212] border-[#27272A] rounded-sm max-w-md">
                  <DialogHeader>
                    <DialogTitle className="font-heading tracking-tight">Assign project to members</DialogTitle>
                  </DialogHeader>
                  <div className="space-y-2 py-2 max-h-96 overflow-y-auto">
                    {members.map((m) => {
                      const already = assignments.find((a) => a.user_id === m.user_id);
                      const selected = assignUserIds.has(m.user_id) || !!already;
                      return (
                        <button
                          key={m.user_id}
                          onClick={() => {
                            if (already) return;
                            const next = new Set(assignUserIds);
                            if (next.has(m.user_id)) next.delete(m.user_id); else next.add(m.user_id);
                            setAssignUserIds(next);
                          }}
                          disabled={!!already}
                          className={`w-full text-left flex items-center justify-between p-3 border transition-colors ${
                            selected ? "border-primary bg-[#1C1C1C]" : "border-[#27272A] hover:bg-[#1C1C1C]"
                          } ${already ? "opacity-70" : ""}`}
                          data-testid={`assign-user-${m.user_id}`}
                        >
                          <div>
                            <div className="text-sm">{m.name}</div>
                            <div className="text-[10px] text-muted-foreground uppercase tracking-[0.2em]">{m.role}</div>
                          </div>
                          {already ? (
                            <span className="text-[10px] uppercase tracking-[0.2em] text-primary">assigned</span>
                          ) : selected ? (
                            <CheckCircle2 className="w-4 h-4 text-primary" />
                          ) : null}
                        </button>
                      );
                    })}
                  </div>
                  <DialogFooter className="gap-2">
                    {assignments.length > 0 && (
                      <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mr-auto self-center">
                        {assignments.length} currently assigned
                      </div>
                    )}
                    <Button
                      onClick={async () => {
                        const ids = Array.from(assignUserIds);
                        if (ids.length === 0) { setAssignProjectOpen(false); return; }
                        try {
                          const { data } = await api.post(`/projects/${pid}/assign`, { user_ids: ids });
                          toast.success(`Assigned ${data.count} member${data.count !== 1 ? "s" : ""}`);
                          setAssignUserIds(new Set());
                          setAssignProjectOpen(false);
                          load();
                        } catch (e) { toast.error(e.response?.data?.detail || "Assign failed"); }
                      }}
                      className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                      data-testid="assign-project-submit-btn"
                    >
                      Assign {assignUserIds.size > 0 ? `${assignUserIds.size}` : ""}
                    </Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            )}
            {myRole !== "reviewer" && (
              <Button
                variant="outline"
                onClick={() => navigate(`/projects/${pid}/deploy`)}
                className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
                data-testid="train-btn"
              >
                <Rocket className="w-4 h-4 mr-2" /> Train
              </Button>
            )}
            {canManage && (<>
            <Button
              variant="outline"
              onClick={() => setImportOpen(true)}
              className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
              data-testid={IMPORT_DATASET.openButton}
            >
              <PackagePlus className="w-4 h-4 mr-2" /> Import
            </Button>
            <Button
              variant="outline"
              onClick={() => setDupesOpen(true)}
              className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
              data-testid={DUPLICATES.openButton}
            >
              <Copy className="w-4 h-4 mr-2" /> Duplicates
            </Button>
            <Button
              variant="outline"
              onClick={() => navigate(`/projects/${pid}/versions`)}
              className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
              data-testid="versions-btn"
            >
              <GitBranch className="w-4 h-4 mr-2" /> Versions
            </Button>
            <Button
              variant="outline"
              onClick={() => navigate(`/projects/${pid}/deploy-pipeline`)}
              className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
              data-testid="deploy-btn"
            >
              <Rocket className="w-4 h-4 mr-2" /> Deploy Pipeline
            </Button>
            </>)}
            {canManage && (
              <Dialog open={settingsOpen} onOpenChange={setSettingsOpen}>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
                    data-testid="project-settings-btn"
                  >
                    <Settings className="w-4 h-4" />
                  </Button>
                </DialogTrigger>
                <DialogContent className="bg-[#121212] border-[#27272A] rounded-sm">
                  <DialogHeader>
                    <DialogTitle className="font-heading tracking-tight">Auto-Label Settings</DialogTitle>
                  </DialogHeader>
                  <div className="space-y-5 py-2">
                    <div>
                      <div className="flex items-center justify-between mb-2">
                        <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Confidence threshold</Label>
                        <span className="text-sm font-bold text-primary" data-testid="confidence-value">{(settings.confidence_threshold * 100).toFixed(0)}%</span>
                      </div>
                      <input
                        type="range"
                        min="0.05"
                        max="0.95"
                        step="0.05"
                        value={settings.confidence_threshold}
                        onChange={(e) => setSettings({ ...settings, confidence_threshold: parseFloat(e.target.value) })}
                        className="w-full accent-primary"
                        data-testid="confidence-slider"
                      />
                      <div className="text-[10px] text-muted-foreground mt-1">Only keep predictions above this confidence level</div>
                    </div>

                    <div>
                      <div className="flex items-center justify-between mb-2">
                        <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Min boxes before fallback</Label>
                        <span className="text-sm font-bold" data-testid="min-boxes-value">{settings.min_boxes_threshold}</span>
                      </div>
                      <input
                        type="range"
                        min="0"
                        max="10"
                        step="1"
                        value={settings.min_boxes_threshold}
                        onChange={(e) => setSettings({ ...settings, min_boxes_threshold: parseInt(e.target.value, 10) })}
                        className="w-full accent-primary"
                        data-testid="min-boxes-slider"
                      />
                      <div className="text-[10px] text-muted-foreground mt-1">If model finds fewer boxes than this, invoke Gemini fallback</div>
                    </div>

                    <label className="flex items-center gap-3 cursor-pointer" data-testid="fallback-toggle-wrap">
                      <input
                        type="checkbox"
                        checked={settings.fallback_to_gemini}
                        onChange={(e) => setSettings({ ...settings, fallback_to_gemini: e.target.checked })}
                        className="w-4 h-4 accent-primary"
                        data-testid="fallback-toggle"
                      />
                      <div>
                        <div className="text-sm">Fall back to Gemini when model is uncertain</div>
                        <div className="text-[10px] text-muted-foreground">If disabled: keep only model predictions (may be empty)</div>
                      </div>
                    </label>

                    <label className="flex items-center gap-3 cursor-pointer" data-testid="show-confidence-toggle-wrap">
                      <input
                        type="checkbox"
                        checked={settings.show_confidence}
                        onChange={(e) => setSettings({ ...settings, show_confidence: e.target.checked })}
                        className="w-4 h-4 accent-primary"
                        data-testid="show-confidence-toggle"
                      />
                      <div>
                        <div className="text-sm">Show confidence scores on annotations</div>
                        <div className="text-[10px] text-muted-foreground">Display % badge next to each auto-labeled box</div>
                      </div>
                    </label>

                    <label className="flex items-center gap-3 cursor-pointer" data-testid="gemini-restrict-toggle-wrap">
                      <input
                        type="checkbox"
                        checked={settings.gemini_restrict_to_classes}
                        onChange={(e) => setSettings({ ...settings, gemini_restrict_to_classes: e.target.checked })}
                        className="w-4 h-4 accent-primary"
                        data-testid="gemini-restrict-toggle"
                      />
                      <div>
                        <div className="text-sm">Restrict Gemini to this project's existing classes</div>
                        <div className="text-[10px] text-muted-foreground">If disabled: Gemini may invent new labels not yet in your class list</div>
                      </div>
                    </label>

                    {settings.gemini_restrict_to_classes && (
                      <div className="pl-7 border-l border-[#27272A]" data-testid="gemini-allowed-classes-list">
                        <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">
                          Allowed classes ({(settings.gemini_allowed_classes ?? project.classes).length}/{project.classes.length})
                        </div>
                        {project.classes.length === 0 ? (
                          <div className="text-xs text-muted-foreground">No classes yet.</div>
                        ) : (
                          <div className="flex flex-wrap gap-x-4 gap-y-2 max-h-40 overflow-y-auto">
                            {project.classes.map((c) => (
                              <label key={c} className="flex items-center gap-2 cursor-pointer" data-testid={`gemini-class-toggle-wrap-${c}`}>
                                <input
                                  type="checkbox"
                                  checked={(settings.gemini_allowed_classes ?? project.classes).includes(c)}
                                  onChange={() => toggleGeminiClass(c)}
                                  className="w-3.5 h-3.5 accent-primary"
                                  data-testid={`gemini-class-toggle-${c}`}
                                />
                                <span className="text-xs">{c}</span>
                              </label>
                            ))}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                  <DialogFooter>
                    <Button
                      onClick={saveSettings}
                      className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                      data-testid="settings-save-btn"
                    >
                      Save Settings
                    </Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            )}
          </div>
        </div>

        {/* Training nudge */}
        {myRole !== "reviewer" && project.image_count > 0 && project.annotated_count >= 30 && (
          <div className="mb-6 panel p-4 flex items-center gap-3 border-l-2 border-l-primary" data-testid="train-nudge">
            <Sparkles className="w-5 h-5 text-primary flex-shrink-0" />
            <div className="flex-1">
              <div className="text-sm font-medium">
                You have {project.annotated_count} approved images — enough to train your own model!
              </div>
              <div className="text-xs text-muted-foreground mt-0.5">
                Train YOLOv8n on your data and start auto-labeling without depending on Gemini.
              </div>
            </div>
            <Button
              size="sm"
              onClick={() => navigate(`/projects/${pid}/deploy`)}
              className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
              data-testid="train-nudge-btn"
            >
              Train Model →
            </Button>
          </div>
        )}

        {/* Stats */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-0 border-l border-t border-[#27272A] mb-10">
          <div className="border-r border-b border-[#27272A] p-5">
            <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">Total Images</div>
            <div className="font-heading text-3xl font-bold" data-testid="stat-total-images">{project.image_count}</div>
          </div>
          <div className="border-r border-b border-[#27272A] p-5">
            <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">Approved</div>
            <div className="font-heading text-3xl font-bold text-primary" data-testid="stat-annotated">{project.annotated_count}</div>
            <div className="text-[11px] text-muted-foreground mt-1" data-testid="stat-awaiting-review">
              {Math.max((project.labeled_count || 0) - project.annotated_count, 0)} labeled, not approved yet
            </div>
          </div>
          <div className="border-r border-b border-[#27272A] p-5">
            <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">Classes</div>
            <div className="font-heading text-3xl font-bold" data-testid="stat-classes">{project.classes.length}</div>
          </div>
          <div className="border-r border-b border-[#27272A] p-5">
            <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">Progress</div>
            <div className="font-heading text-3xl font-bold">{progress}%</div>
            <div className="mt-2 h-1 bg-[#27272A]">
              <div className="h-full bg-primary transition-all" style={{ width: `${progress}%` }} />
            </div>
          </div>
        </div>

        {/* Classes */}
        <div className="mb-10">
          <div className="flex items-center justify-between mb-3">
            <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">
              Class Labels {project.classes.length > 0 && `(${project.classes.length})`}
              {project.classes_locked && (
                <span className="ml-3 inline-flex items-center gap-1 normal-case tracking-normal text-[10px] text-yellow-500"
                  title="Class order matches the imported dataset. New labels can only be added explicitly; classes can't be deleted or merged."
                  data-testid="classes-locked-badge">
                  <Lock className="w-3 h-3" /> order locked
                </span>
              )}
            </div>
            {canManage && (
              <Dialog open={bulkClassOpen} onOpenChange={setBulkClassOpen}>
                <DialogTrigger asChild>
                  <Button
                    variant="outline"
                    size="sm"
                    className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-[10px] uppercase tracking-[0.2em] h-7"
                    data-testid="manage-classes-btn"
                  >
                    Manage Classes
                  </Button>
                </DialogTrigger>
                <DialogContent className="bg-[#121212] border-[#27272A] rounded-sm max-w-lg">
                  <DialogHeader>
                    <DialogTitle className="font-heading tracking-tight">Manage Classes</DialogTitle>
                  </DialogHeader>
                  <div className="space-y-4 py-2">
                    <div>
                      <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">
                        Add multiple classes (comma or new-line separated)
                      </Label>
                      <textarea
                        value={bulkClassText}
                        onChange={(e) => setBulkClassText(e.target.value)}
                        placeholder="car, person, dog&#10;bicycle&#10;truck"
                        rows={4}
                        className="w-full rounded-sm bg-transparent border border-[#27272A] p-3 text-xs font-mono focus:outline-none focus:ring-1 focus:ring-primary focus:border-primary"
                        data-testid="bulk-classes-input"
                      />
                    </div>
                    {project.classes.length > 0 && (
                      <div>
                        <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">
                          Existing classes
                        </Label>
                        <div className="flex flex-wrap gap-2 max-h-40 overflow-y-auto">
                          {project.classes.map((c) => (
                            <span key={c} className="inline-flex items-center gap-1 text-xs px-2 py-1 border border-[#27272A] bg-[#0a0a0a]" data-testid={`class-chip-${c}`}>
                              {renaming?.from === c ? (
                                <input
                                  autoFocus
                                  value={renaming.value}
                                  onChange={(e) => setRenaming({ from: c, value: e.target.value })}
                                  onKeyDown={(e) => { if (e.key === "Enter") submitRename(); if (e.key === "Escape") setRenaming(null); }}
                                  onBlur={() => setRenaming(null)}
                                  maxLength={40}
                                  className="w-28 bg-transparent border border-primary px-1 text-xs focus:outline-none"
                                  data-testid={CLASSES.renameInput}
                                />
                              ) : (<>
                                {c}
                                <button
                                  onClick={() => setRenaming({ from: c, value: c })}
                                  className="text-muted-foreground hover:text-primary"
                                  data-testid={CLASSES.rename(c)}
                                  title="Rename class (updates every image)"
                                >
                                  <Pencil className="w-3 h-3" />
                                </button>
                              </>)}
                              <button
                                onClick={() => removeClass(c)}
                                className="text-muted-foreground hover:text-destructive"
                                data-testid={`remove-class-${c}`}
                                title="Remove class"
                              >
                                <XCircle className="w-3 h-3" />
                              </button>
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                  <DialogFooter>
                    <Button
                      onClick={addBulkClasses}
                      disabled={!bulkClassText.trim()}
                      className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                      data-testid="bulk-classes-submit"
                    >
                      Add Classes
                    </Button>
                  </DialogFooter>
                </DialogContent>
              </Dialog>
            )}
          </div>
          {project.classes.length === 0 ? (
            <div className="text-xs text-muted-foreground">No classes yet. {canManage && "Click Manage Classes to add multiple at once."}</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {project.classes.map((c) => (
                <span key={c} className="text-xs px-3 py-1 border border-[#27272A] bg-[#121212]" data-testid={`class-tag-${c}`}>
                  {c}
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Upload zone */}
        <Tabs defaultValue="images" className="space-y-6">
          <TabsList className="bg-transparent border border-[#27272A] rounded-sm p-0 h-auto">
            <TabsTrigger value="images" className="rounded-sm data-[state=active]:bg-[#1C1C1C] data-[state=active]:text-primary text-xs uppercase tracking-[0.2em] px-4 py-2" data-testid="tab-images">
              Images ({counts.total})
            </TabsTrigger>
            {myRole !== "reviewer" && <TabsTrigger value="upload" className="rounded-sm data-[state=active]:bg-[#1C1C1C] data-[state=active]:text-primary text-xs uppercase tracking-[0.2em] px-4 py-2" data-testid="tab-upload">
              Upload
            </TabsTrigger>}
            {myRole !== "reviewer" && <TabsTrigger value="video" className="rounded-sm data-[state=active]:bg-[#1C1C1C] data-[state=active]:text-primary text-xs uppercase tracking-[0.2em] px-4 py-2" data-testid="tab-video">
              Video ({videos.length})
            </TabsTrigger>}
            <TabsTrigger value="queue" className="rounded-sm data-[state=active]:bg-[#1C1C1C] data-[state=active]:text-primary text-xs uppercase tracking-[0.2em] px-4 py-2" data-testid="tab-queue" onClick={() => !alQueue && loadALQueue()}>
              <TrendingUp className="w-3 h-3 mr-2" /> AL Queue
            </TabsTrigger>
          </TabsList>

          <TabsContent value="upload">
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={onDrop}
              onClick={() => fileInputRef.current?.click()}
              className="border-2 border-dashed border-[#27272A] hover:border-primary p-16 text-center cursor-pointer transition-colors"
              data-testid="upload-dropzone"
            >
              <Upload className="w-10 h-10 text-primary mx-auto mb-6" strokeWidth={1.5} />
              <h3 className="font-heading text-xl mb-2">Drop images here</h3>
              <p className="text-sm text-muted-foreground mb-4">or click to browse · jpg, png, webp · max 10MB each</p>
              <Button
                disabled={uploading}
                className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                data-testid="upload-select-btn"
              >
                {uploading ? "Uploading..." : "Select Files"}
              </Button>
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                onChange={(e) => upload(Array.from(e.target.files))}
                data-testid="upload-file-input"
              />
            </div>
          </TabsContent>

          <TabsContent value="images">
            <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
              <div className="flex items-center gap-2 border border-[#27272A] p-1 rounded-sm" data-testid="status-filter">
                {[
                  { id: "all", label: "All" },
                  { id: "unassigned", label: "Unassigned" },
                  { id: "assigned", label: "Assigned" },
                  { id: "submitted", label: "In Review" },
                  { id: "approved", label: "Approved" },
                  { id: "rejected", label: "Rejected" },
                ].map((f) => (
                  <button
                    key={f.id}
                    onClick={() => setStatusFilter(f.id)}
                    className={`px-3 py-1 text-[10px] uppercase tracking-[0.2em] transition-colors ${
                      statusFilter === f.id ? "bg-[#1C1C1C] text-primary" : "text-muted-foreground hover:text-foreground"
                    }`}
                    data-testid={`filter-${f.id}`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              {canManage && (
                <Select value={assigneeFilter} onValueChange={setAssigneeFilter}>
                  <SelectTrigger className="w-[220px] rounded-sm border-[#27272A] bg-transparent text-xs" data-testid="assignee-filter">
                    <SelectValue placeholder="All members" />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All members ({counts.total})</SelectItem>
                    <SelectItem value="unassigned">Unassigned ({assigneeCount("unassigned")})</SelectItem>
                    {members.map((m) => (
                      <SelectItem key={m.user_id} value={m.user_id}>
                        {m.name} ({assigneeCount(m.user_id)})
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}

              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  onClick={() => setExportOpen(true)}
                  className="rounded-sm border-[#27272A] bg-transparent text-xs uppercase tracking-[0.2em]"
                  data-testid={DATASET_EXPORT.button}
                >
                  <Download className="w-3 h-3 mr-2" /> {selectedIds.size > 0 ? `Export (${selectedIds.size})` : "Export all"}
                </Button>
                <Dialog open={exportOpen} onOpenChange={(o) => { if (!exporting) setExportOpen(o); }}>
                  <DialogContent className="bg-[#0a0a0a] border-[#27272A] rounded-sm" data-testid={DATASET_EXPORT.dialog}>
                    <DialogHeader><DialogTitle>{selectedIds.size > 0 ? `Export ${selectedIds.size} selected image${selectedIds.size !== 1 ? "s" : ""}` : "Export all images"}</DialogTitle></DialogHeader>
                    <div className="space-y-3">
                      <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Format</Label>
                      <Select value={exportFormat} onValueChange={setExportFormat}>
                        <SelectTrigger className="rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.format}><SelectValue /></SelectTrigger>
                        <SelectContent className="bg-[#121212] border-[#27272A] rounded-sm">
                          <SelectItem value="yolo">YOLO</SelectItem>
                          <SelectItem value="yolo_obb">YOLO OBB</SelectItem>
                          <SelectItem value="coco">COCO</SelectItem>
                          <SelectItem value="voc">Pascal VOC</SelectItem>
                        </SelectContent>
                      </Select>
                      <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Uploaded between (optional)</Label>
                      <div className="flex items-center gap-2">
                        <Input type="date" value={dateFrom} max={dateTo || undefined} onChange={(e) => setDateFrom(e.target.value)} className="w-40 h-8 rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.dateFrom} />
                        <span className="text-xs text-muted-foreground">and</span>
                        <Input type="date" value={dateTo} min={dateFrom || undefined} onChange={(e) => setDateTo(e.target.value)} className="w-40 h-8 rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.dateTo} />
                        {(dateFrom || dateTo) && <button type="button" className="text-xs text-muted-foreground underline" onClick={() => { setDateFrom(""); setDateTo(""); }}>Clear</button>}
                      </div>
                      <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Which images</Label>
                      <div className="space-y-2 text-sm" data-testid={DATASET_EXPORT.scope}>
                        {[["all", "All approved"], ...(selectedIds.size > 0 ? [["selected", `Selected (${selectedIds.size})`]] : []), ["range", "Range (newest first)"], ["unexported", "Not yet exported"]].map(([v, label]) => (
                          <label key={v} className="flex items-center gap-2 cursor-pointer">
                            <input type="radio" name="export-scope" checked={exportScope === v} onChange={() => setExportScope(v)} />
                            {label}
                          </label>
                        ))}
                        {exportScope === "range" && (
                          <div className="flex items-center gap-2 pl-6">
                            <span className="text-xs text-muted-foreground">From #</span>
                            <Input type="number" min="1" value={rangeFrom} onChange={(e) => setRangeFrom(e.target.value)} className="w-24 h-8 rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.rangeFrom} />
                            <span className="text-xs text-muted-foreground">to #</span>
                            <Input type="number" min="1" value={rangeTo} onChange={(e) => setRangeTo(e.target.value)} className="w-24 h-8 rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.rangeTo} />
                          </div>
                        )}
                        {exportScope === "unexported" && (
                          <div className="flex items-center gap-2 pl-6">
                            <span className="text-xs text-muted-foreground">Next</span>
                            <Input type="number" min="1" value={unexportedLimit} onChange={(e) => setUnexportedLimit(e.target.value)} className="w-24 h-8 rounded-sm bg-transparent border-[#27272A]" data-testid={DATASET_EXPORT.limit} />
                            <span className="text-xs text-muted-foreground">images (blank = all remaining)</span>
                          </div>
                        )}
                        <p className="text-xs text-muted-foreground" data-testid={DATASET_EXPORT.summary}>
                          {approvedList
                            ? `${exportFormat === "split" ? approvedList.length : scopeCount} to export. ${approvedList.length} approved, ${exportedCount} already exported, ${approvedList.length - exportedCount} remaining.`
                            : "Counting..."}
                        </p>
                      </div>
                      <p className="text-xs text-muted-foreground">Downloads a zip with the images and their annotations. Only approved images are included. Above 20,000 images the export is split into several zips; extract them all into the same folder to get one dataset.</p>
                    </div>
                    <DialogFooter>
                      <Button variant="outline" onClick={() => setExportOpen(false)} disabled={exporting} className="rounded-sm border-[#27272A] bg-transparent text-xs uppercase tracking-[0.2em]">Cancel</Button>
                      <Button onClick={runExport} disabled={exporting} className="rounded-sm text-xs uppercase tracking-[0.2em] font-bold" data-testid={DATASET_EXPORT.confirm}>
                        {exporting ? <Loader2 className="w-3 h-3 mr-2 animate-spin" /> : <Download className="w-3 h-3 mr-2" />} {exporting ? (exportProgress || "Exporting...") : "Download zip"}
                      </Button>
                    </DialogFooter>
                  </DialogContent>
                </Dialog>
                {canReview && selectedIds.size > 0 && (
                  <Button
                    variant="outline"
                    onClick={() => openBulkApprove("approve")}
                    className="rounded-sm border-[#22C55E] text-[#22C55E] bg-transparent hover:bg-[#22C55E]/10 text-xs uppercase tracking-[0.2em]"
                    data-testid="bulk-approve-btn"
                  >
                    <CheckCircle2 className="w-3 h-3 mr-2" /> Approve ({selectedIds.size})
                  </Button>
                )}
                {canReview && selectedIds.size > 0 && (
                  <Button
                    variant="outline"
                    onClick={() => openBulkApprove("reject")}
                    className="rounded-sm border-destructive text-destructive bg-transparent hover:bg-destructive/10 text-xs uppercase tracking-[0.2em]"
                    data-testid="bulk-reject-btn"
                  >
                    <XCircle className="w-3 h-3 mr-2" /> Reject ({selectedIds.size})
                  </Button>
                )}
                <AlertDialog open={!!approveInfo} onOpenChange={(o) => { if (!o && !approving) setApproveInfo(null); }}>
                  <AlertDialogContent className="bg-[#121212] border-[#27272A] rounded-sm">
                    <AlertDialogHeader>
                      <AlertDialogTitle className="font-heading tracking-tight">{approveInfo?.decision === "reject" ? "Reject" : "Approve"} {approveInfo?.submitted} image{approveInfo?.submitted === 1 ? "" : "s"}?</AlertDialogTitle>
                      <AlertDialogDescription>
                        {approveInfo?.decision === "reject" ? "This marks them rejected and notifies the annotators." : "This marks them approved and notifies the annotators."}
                        {approveInfo && approveInfo.submitted < approveInfo.total ? ` ${approveInfo.total - approveInfo.submitted} of the ${approveInfo.total} selected are not in review and will be skipped.` : ""}
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel disabled={approving} className="rounded-sm">Cancel</AlertDialogCancel>
                      <Button onClick={confirmBulkApprove} disabled={approving} className={approveInfo?.decision === "reject" ? "rounded-sm bg-destructive text-white hover:bg-destructive/90" : "rounded-sm bg-[#22C55E] text-black hover:bg-[#22C55E]/90"} data-testid="bulk-approve-confirm">
                        {approveInfo?.decision === "reject" ? (approving ? "Rejecting..." : "Reject") : (approving ? "Approving..." : "Approve")}
                      </Button>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
                {canManage && selectedIds.size > 0 && (
                  <Button
                    variant="outline"
                    onClick={() => askDelete([...selectedIds])}
                    className="rounded-sm border-destructive text-destructive bg-transparent hover:bg-destructive/10 text-xs uppercase tracking-[0.2em]"
                    data-testid={DATASET_DELETE.bulkButton}
                  >
                    <Trash2 className="w-3 h-3 mr-2" /> Delete ({selectedIds.size})
                  </Button>
                )}
                <AlertDialog open={!!deleteIds} onOpenChange={(o) => { if (!o && !deleting) setDeleteIds(null); }}>
                  <AlertDialogContent className="bg-[#121212] border-[#27272A] rounded-sm" data-testid={DATASET_DELETE.dialog}>
                    <AlertDialogHeader>
                      <AlertDialogTitle>Delete {deleteIds?.length} image{deleteIds?.length === 1 ? "" : "s"}?</AlertDialogTitle>
                      <AlertDialogDescription>
                        This removes the image{deleteIds?.length === 1 ? "" : "s"}, annotations and comments from the project. It cannot be undone.
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    {deleteIds && countApproved(approvalList || images, deleteIds) > 0 && (
                      <label className="flex items-start gap-2 text-sm text-destructive cursor-pointer">
                        <input type="checkbox" checked={alsoApproved} onChange={(e) => setAlsoApproved(e.target.checked)} className="mt-1" data-testid={DATASET_DELETE.alsoApproved} />
                        <span>Also delete {countApproved(approvalList || images, deleteIds)} approved image{countApproved(approvalList || images, deleteIds) === 1 ? "" : "s"} (they are kept unless this is ticked)</span>
                      </label>
                    )}
                    <AlertDialogFooter>
                      <AlertDialogCancel disabled={deleting} className="rounded-sm" data-testid={DATASET_DELETE.cancel}>Cancel</AlertDialogCancel>
                      <Button onClick={confirmDelete} disabled={deleting} className="rounded-sm bg-destructive text-white hover:bg-destructive/90" data-testid={DATASET_DELETE.confirm}>
                        {deleting ? "Deleting..." : "Delete"}
                      </Button>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
                {canManage && selectedIds.size > 0 && (
                  <Dialog open={bulkOpen} onOpenChange={setBulkOpen}>
                    <DialogTrigger asChild>
                      <Button variant="outline" className="rounded-sm border-primary text-primary bg-[#1C1C1C] hover:bg-[#252525] text-xs uppercase tracking-[0.2em]" data-testid="bulk-assign-btn">
                        <UserPlus className="w-4 h-4 mr-2" /> Bulk Assign ({selectedIds.size})
                      </Button>
                    </DialogTrigger>                    <DialogContent className="bg-[#121212] border-[#27272A] rounded-sm">
                      <DialogHeader>
                        <DialogTitle className="font-heading tracking-tight">{bulkFor === "review" ? "Assign review of" : "Assign"} {selectedIds.size} images</DialogTitle>
                      </DialogHeader>
                      <div className="space-y-4 py-2">
                        <div className="flex border border-[#27272A] rounded-sm overflow-hidden text-xs uppercase tracking-[0.2em]">
                          {[["annotate", "Annotation"], ["review", "Review"]].map(([f, label]) => (
                            <button key={f} type="button" onClick={() => { setBulkFor(f); setBulkUser(""); setBulkSplitUsers([]); }}
                              className={`flex-1 py-2 transition-colors ${bulkFor === f ? "bg-primary text-black font-bold" : "text-muted-foreground hover:text-primary"}`}
                              data-testid={`bulk-for-${f}`}>{label}</button>
                          ))}
                        </div>
                        <div className="flex border border-[#27272A] rounded-sm overflow-hidden text-xs uppercase tracking-[0.2em]">
                          {[["single", "Assign to one"], ["split", "Split between members"]].map(([mode, label]) => (
                            <button key={mode} type="button" onClick={() => setBulkMode(mode)}
                              className={`flex-1 py-2 transition-colors ${bulkMode === mode ? "bg-primary text-black font-bold" : "text-muted-foreground hover:text-primary"}`}
                              data-testid={`bulk-mode-${mode}`}>{label}</button>
                          ))}
                        </div>
                        {bulkMode === "split" ? (() => {
                          const reviewing = bulkFor === "review";
                          const pool = reviewing ? members.filter((m) => ["owner", "admin", "reviewer"].includes(m.role)) : members;
                          const firstRole = reviewing ? "reviewer" : "annotator";
                          const rank = (r) => (r === firstRole ? 0 : r === (reviewing ? "admin" : "reviewer") ? 1 : 2);
                          const sorted = [...pool].sort((a, b) => rank(a.role) - rank(b.role));
                          const k = bulkSplitUsers.length;
                          const base = k ? Math.floor(selectedIds.size / k) : 0;
                          const extra = k ? selectedIds.size % k : 0;
                          const countFor = (uid) => { const i = bulkSplitUsers.indexOf(uid); return i < 0 ? 0 : base + (i < extra ? 1 : 0); };
                          const roleIds = pool.filter((m) => m.role === firstRole).map((m) => m.user_id);
                          return (
                            <div>
                              <div className="flex items-center justify-between mb-2">
                                <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Members</Label>
                                <div className="flex gap-3 text-[10px] uppercase tracking-[0.15em]">
                                  <button type="button" className="text-primary hover:underline" onClick={() => setBulkSplitUsers(roleIds)} data-testid="bulk-split-all-annotators">All {firstRole}s</button>
                                  <button type="button" className="text-muted-foreground hover:underline" onClick={() => setBulkSplitUsers([])}>Clear</button>
                                </div>
                              </div>
                              <div className="border border-[#27272A] max-h-48 overflow-y-auto divide-y divide-[#27272A]">
                                {sorted.map((m) => (
                                  <label key={m.user_id} className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer hover:bg-[#1C1C1C]">
                                    <input type="checkbox" checked={bulkSplitUsers.includes(m.user_id)}
                                      onChange={(e) => setBulkSplitUsers(e.target.checked ? [...bulkSplitUsers, m.user_id] : bulkSplitUsers.filter((u) => u !== m.user_id))}
                                      data-testid={`bulk-split-member-${m.user_id}`} />
                                    <span className="flex-1">{m.name} <span className="text-muted-foreground">({m.role})</span></span>
                                    {bulkSplitUsers.includes(m.user_id) && <span className="text-xs text-primary">{countFor(m.user_id)}</span>}
                                  </label>
                                ))}
                              </div>
                              <p className="text-xs text-muted-foreground mt-2" data-testid="bulk-split-preview">
                                {k === 0 ? "Tick members to split between" : `${selectedIds.size} images → ${k} member${k !== 1 ? "s" : ""}: ${bulkSplitUsers.map(countFor).join(" / ")}`}
                              </p>
                            </div>
                          );
                        })() : (
                        <div>
                          <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">Assignee</Label>
                          <Select value={bulkUser} onValueChange={setBulkUser}>
                            <SelectTrigger className="rounded-sm bg-transparent border-[#27272A]" data-testid="bulk-user-select">
                              <SelectValue placeholder="Choose member" />
                            </SelectTrigger>
                            <SelectContent className="bg-[#121212] border-[#27272A] rounded-sm">
                              {(bulkFor === "review" ? members.filter((m) => ["owner", "admin", "reviewer"].includes(m.role)) : members).map((m) => (
                                <SelectItem key={m.user_id} value={m.user_id}>{m.name} ({m.role})</SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                        </div>
                        )}
                        {bulkFor === "annotate" && (<>
                        <div>
                          <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">Priority</Label>
                          <Select value={bulkPriority} onValueChange={setBulkPriority}>
                            <SelectTrigger className="rounded-sm bg-transparent border-[#27272A]" data-testid="bulk-priority-select">
                              <SelectValue placeholder="(keep current)" />
                            </SelectTrigger>
                            <SelectContent className="bg-[#121212] border-[#27272A] rounded-sm">
                              <SelectItem value="low">Low</SelectItem>
                              <SelectItem value="medium">Medium</SelectItem>
                              <SelectItem value="high">High</SelectItem>
                            </SelectContent>
                          </Select>
                        </div>
                        <div>
                          <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">Task notes</Label>
                          <Input value={bulkNotes} onChange={(e) => setBulkNotes(e.target.value)} placeholder="Optional instructions" className="rounded-sm bg-transparent border-[#27272A] focus-visible:ring-primary" data-testid="bulk-notes-input" />
                        </div>
                        </>)}
                        {bulkFor === "review" && (
                          <p className="text-xs text-muted-foreground">Only the chosen reviewer (and owners/admins) can review these images. Images that are already approved are skipped.</p>
                        )}
                      </div>
                      <DialogFooter>
                        <Button
                          onClick={async () => {
                            const split = bulkMode === "split";
                            if (split ? bulkSplitUsers.length === 0 : !bulkUser) { toast.error("Pick a member"); return; }
                            try {
                              let data;
                              if (bulkFor === "review") {
                                // Grid order, so each reviewer's block matches what the user sees.
                                const shownIds = (await fetchFilterIds())
                                  .map((img) => img.id).filter((id) => selectedIds.has(id));
                                const shownSet = new Set(shownIds);
                                selectedIds.forEach((id) => { if (!shownSet.has(id)) shownIds.push(id); });
                                ({ data } = await api.post(`/projects/${pid}/images/bulk-assign-review`, {
                                  image_ids: shownIds,
                                  user_ids: split ? bulkSplitUsers : [bulkUser],
                                }));
                              } else if (split) {
                                // Grid order, so each member's block matches what the user sees.
                                const orderedIds = (await fetchFilterIds())
                                  .map((img) => img.id).filter((id) => selectedIds.has(id));
                                // Selected images hidden by the status filter go last so none are dropped.
                                const shown = new Set(orderedIds);
                                selectedIds.forEach((id) => { if (!shown.has(id)) orderedIds.push(id); });
                                ({ data } = await api.post(`/projects/${pid}/images/bulk-assign-split`, {
                                  image_ids: orderedIds,
                                  user_ids: bulkSplitUsers,
                                  priority: bulkPriority || undefined,
                                  notes: bulkNotes || undefined,
                                }));
                              } else {
                                ({ data } = await api.post(`/projects/${pid}/images/bulk-assign`, {
                                  image_ids: Array.from(selectedIds),
                                  user_id: bulkUser,
                                  priority: bulkPriority || undefined,
                                  notes: bulkNotes || undefined,
                                }));
                              }
                              toast.success(bulkFor === "review"
                                ? `${data.updated} image${data.updated !== 1 ? "s" : ""} assigned for review`
                                : split
                                ? `Assigned ${data.updated} image${data.updated !== 1 ? "s" : ""} across ${data.assignments.length} member${data.assignments.length !== 1 ? "s" : ""}`
                                : `Assigned ${data.updated} image${data.updated !== 1 ? "s" : ""}`);
                              setSelectedIds(new Set());
                              setBulkOpen(false);
                              setBulkUser(""); setBulkPriority(""); setBulkNotes("");
                              setBulkMode("single"); setBulkSplitUsers([]); setBulkFor("annotate");
                              load();
                            } catch (e) { toast.error(e.response?.data?.detail || "Assign failed"); }
                          }}
                          className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                          data-testid="bulk-submit-btn"
                        >
                          Assign
                        </Button>
                      </DialogFooter>
                    </DialogContent>
                  </Dialog>
                )}
                {(
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={async () => {
                      let all;
                      try { all = await fetchFilterIds(); } catch (e) { toast.error("Failed to select all"); return; }
                      const filteredIds = all.map((i) => i.id);
                      const allSelected = filteredIds.every((id) => selectedIds.has(id));
                      if (allSelected) {
                        // Deselect all filtered
                        const next = new Set(selectedIds);
                        filteredIds.forEach((id) => next.delete(id));
                        setSelectedIds(next);
                      } else {
                        // Select all filtered (union)
                        const next = new Set(selectedIds);
                        filteredIds.forEach((id) => next.add(id));
                        setSelectedIds(next);
                      }
                    }}
                    className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em] h-8"
                    data-testid="select-all-btn"
                    title="Tip: Shift+click photos to select a range, Ctrl/Cmd+click to add or remove one"
                  >
                    {(() => {
                      const allSelected = !!filterIds && filterIds.length > 0 && filterIds.every((i) => selectedIds.has(i.id));
                      return allSelected ? `Deselect All (${imgTotal})` : `Select All (${imgTotal})`;
                    })()}
                  </Button>
                )}
                {selectedIds.size > 0 && (
                  <Button variant="ghost" size="sm" onClick={() => setSelectedIds(new Set())} className="rounded-sm h-8 text-xs uppercase tracking-[0.2em]" data-testid="clear-selection-btn">
                    Clear
                  </Button>
                )}
                <Button
                  variant="outline"
                  onClick={() => navigate(`/projects/${pid}/activity`)}
                  className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
                  data-testid="activity-btn"
                >
                  <ActivityIcon className="w-4 h-4 mr-2" /> Activity
                </Button>
                {myRole !== "reviewer" && <Button
                  onClick={openBatchLabel}
                  disabled={batchJob && batchJob.status !== "completed"}
                  variant="outline"
                  className="rounded-sm border-[#27272A] bg-transparent hover:bg-[#1C1C1C] hover:border-primary hover:text-primary text-xs uppercase tracking-[0.2em]"
                  data-testid="batch-label-btn"
                >
                  <Sparkles className="w-4 h-4 mr-2" />
                  {batchJob && batchJob.status !== "completed"
                    ? `Labeling ${batchJob.processed}/${batchJob.total}...`
                    : "Batch Auto-Label"}
                </Button>}
              </div>
            </div>

            <Dialog open={batchOpen} onOpenChange={setBatchOpen}>
              <DialogContent className="bg-[#121212] border-[#27272A] rounded-sm" data-testid="batch-dialog">
                <DialogHeader>
                  <DialogTitle className="font-heading tracking-tight">Batch Auto-Label</DialogTitle>
                </DialogHeader>
                <div className="space-y-4 py-2">
                  <div className="text-sm">
                    Label {unlabeledCount} unlabeled image{unlabeledCount > 1 ? "s" : ""} using{" "}
                    <span className="text-primary font-bold">{project?.active_model ? (project.active_model.model_arch || "trained model") : "Gemini"}</span>
                    {project?.active_model && settings.fallback_to_gemini ? " + Gemini fallback" : ""}.
                  </div>
                  <div>
                    <div className="flex items-center justify-between mb-2">
                      <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Confidence threshold</Label>
                      <span className="text-sm font-bold text-primary">{(settings.confidence_threshold * 100).toFixed(0)}%</span>
                    </div>
                    <input
                      type="range" min="0.05" max="0.95" step="0.05"
                      value={settings.confidence_threshold}
                      onChange={(e) => setSettings({ ...settings, confidence_threshold: parseFloat(e.target.value) })}
                      className="w-full accent-primary"
                    />
                  </div>
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox" checked={settings.fallback_to_gemini}
                      onChange={(e) => setSettings({ ...settings, fallback_to_gemini: e.target.checked })}
                      className="w-4 h-4 accent-primary" data-testid="batch-fallback-toggle"
                    />
                    <div className="text-sm">Fall back to Gemini when model is uncertain</div>
                  </label>
                  <label className="flex items-center gap-3 cursor-pointer">
                    <input
                      type="checkbox" checked={settings.gemini_restrict_to_classes}
                      onChange={(e) => setSettings({ ...settings, gemini_restrict_to_classes: e.target.checked })}
                      className="w-4 h-4 accent-primary" data-testid="batch-restrict-toggle"
                    />
                    <div className="text-sm">Restrict Gemini to this project's classes</div>
                  </label>
                  <div className="text-[10px] text-muted-foreground">
                    More options (min boxes, allowed classes) are in Auto-Label Settings. Changes here are saved to the project.
                  </div>
                </div>
                <DialogFooter>
                  <Button
                    onClick={startBatchLabel}
                    className="rounded-sm bg-primary text-black hover:bg-cyan-400 text-xs uppercase tracking-[0.2em] font-bold"
                    data-testid="batch-start-btn"
                  >
                    Start
                  </Button>
                </DialogFooter>
              </DialogContent>
            </Dialog>

            {batchJob && batchJob.status !== "completed" && (
              <div className="mb-4 panel p-3">
                <div className="flex items-center justify-between mb-2 text-xs">
                  <span className="text-primary uppercase tracking-[0.2em]">Batch job · {batchJob.status}</span>
                  <span className="text-muted-foreground">
                    {batchJob.processed}/{batchJob.total} · {batchJob.labeled} labeled · {batchJob.failed} failed
                    {batchJob.source_counts && (
                      <span className="ml-2 text-primary" data-testid="batch-source-counts">
                        · {Object.entries(batchJob.source_counts).filter(([, n]) => n > 0).map(([k, n]) => `${sourceLabel(k)} ${n}`).join(" / ") || "no results yet"}
                        {batchJob.skipped > 0 && ` · ${batchJob.skipped} skipped`}
                      </span>
                    )}
                  </span>
                </div>
                <div className="h-1 bg-[#27272A]">
                  <div
                    className="h-full bg-primary transition-all"
                    style={{ width: `${Math.round((batchJob.processed / batchJob.total) * 100)}%` }}
                    data-testid="batch-progress"
                  />
                </div>
                {batchJob.current && (
                  <div className="mt-3 flex justify-center" data-testid="batch-live-preview">
                    <div className="relative inline-block">
                      <img
                        src={fileUrl(batchJob.current.storage_path)}
                        alt="Currently labeling"
                        className="max-h-72 max-w-full block"
                      />
                      {(batchJob.current.boxes || []).map((b, i) => (
                        <div
                          key={i}
                          className="absolute border-2 border-primary pointer-events-none"
                          style={{ left: `${b.x * 100}%`, top: `${b.y * 100}%`, width: `${b.w * 100}%`, height: `${b.h * 100}%` }}
                        >
                          <span className="absolute -top-5 left-0 bg-primary text-black text-[10px] px-1 whitespace-nowrap">{b.label}</span>
                        </div>
                      ))}
                      <div className="absolute bottom-1 left-1 bg-black/70 text-[10px] px-1.5 py-0.5 text-primary">
                        {batchJob.current.analyzing
                          ? "Analyzing..."
                          : `${(batchJob.current.boxes || []).length} boxes · ${sourceLabel(batchJob.current.source)}`}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {(() => {
              const filtered = images;
              if (filtered.length === 0) {
                return (
                  <div className="border border-dashed border-[#27272A] p-16 text-center">
                    <ImageIcon className="w-10 h-10 text-muted-foreground mx-auto mb-6" strokeWidth={1.5} />
                    <h3 className="font-heading text-xl mb-2">
                      {statusFilter === "all" && assigneeFilter === "all" ? "No images yet" : "No matching images"}
                    </h3>
                    <p className="text-sm text-muted-foreground mb-6">
                      {statusFilter === "all" && assigneeFilter === "all" ? "Upload images or extract frames from a video." : "Try a different filter or start annotating."}
                    </p>
                  </div>
                );
              }
              return (
                <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
                  {filtered.map((img) => {
                    const rs = img.review_status || "unassigned";
                    const badgeMeta = rs === "approved" ? { color: "bg-[#22C55E] text-black", icon: CheckCircle2 } :
                                      rs === "rejected" ? { color: "bg-destructive text-white", icon: XCircle } :
                                      rs === "submitted" ? { color: "bg-[#EAB308] text-black", icon: Send } :
                                      rs === "assigned" ? { color: "bg-primary text-black", icon: Clock } :
                                      null;
                    const Icon = badgeMeta?.icon;
                    return (
                      <div
                        key={img.id}
                        onClick={(e) => {
                          if (e.shiftKey || e.ctrlKey || e.metaKey || selectedIds.size > 0) {
                            handleSelectClick(e, img, filtered);
                          } else {
                            navigate(`/projects/${pid}/annotate/${img.id}`);
                          }
                        }}
                        className={`relative group cursor-pointer border overflow-hidden bg-[#0a0a0a] transition-colors ${
                          selectedIds.has(img.id) ? "border-primary" : "border-[#27272A] hover:border-primary"
                        }`}
                        data-testid={`image-card-${img.id}`}
                      >
                        {(
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              handleSelectClick(e, img, filtered);
                            }}
                            className={`absolute top-2 right-2 z-10 w-5 h-5 border transition-colors flex items-center justify-center ${
                              selectedIds.has(img.id) ? "bg-primary border-primary" : "bg-[#050505]/80 border-[#27272A] opacity-0 group-hover:opacity-100"
                            }`}
                            data-testid={`select-image-${img.id}`}
                          >
                            {selectedIds.has(img.id) && <CheckCircle2 className="w-3 h-3 text-black" />}
                          </button>
                        )}
                        <div className="aspect-square relative">
                          <img
                            src={fileUrl(img.storage_path)}
                            alt={img.filename}
                            className="w-full h-full object-cover"
                            draggable={false}
                            loading="lazy"
                          />
                          {img.review_status === "approved" && (
                            <div className="absolute top-2 right-2 bg-primary text-black w-6 h-6 flex items-center justify-center" title="Approved">
                              <CheckCircle2 className="w-4 h-4" />
                            </div>
                          )}
                          {badgeMeta && (
                            <div className={`absolute bottom-2 left-2 px-1.5 py-0.5 text-[9px] uppercase tracking-wider flex items-center gap-1 ${badgeMeta.color}`} title={`Status: ${rs}${img.reviewer_id ? ` · Reviewer: ${members.find((m) => m.user_id === img.reviewer_id)?.name || "assigned"}` : ""}`} data-testid={`status-badge-${img.id}`}>
                              <Icon className="w-2.5 h-2.5" /> {rs === "submitted" ? "review" : rs}
                            </div>
                          )}
                          {img.from_video && (
                            <div className="absolute bottom-2 right-2 bg-[#050505]/80 text-primary px-1.5 py-0.5 text-[9px] uppercase tracking-wider flex items-center gap-1" title="From video">
                              <Film className="w-2.5 h-2.5" /> Video
                            </div>
                          )}
                          {canManage && <button
                            onClick={(e) => askDelete([img.id], e)}
                            className="absolute top-2 left-2 bg-[#050505]/80 text-muted-foreground hover:text-destructive w-6 h-6 flex items-center justify-center"
                            title="Delete image"
                            data-testid={`delete-image-${img.id}`}
                          >
                            <Trash2 className="w-3 h-3" />
                          </button>}
                        </div>
                        <div className="p-2 border-t border-[#27272A]">
                          <div className="text-[10px] truncate text-muted-foreground">{img.filename}</div>
                          <div className="text-[10px] truncate text-muted-foreground" data-testid={`assignee-${img.id}`}>
                            {img.assigned_to ? (assigneeName(img.assigned_to) || "Unknown member") : "Unassigned"}
                          </div>
                          <div className="text-[10px] truncate text-muted-foreground" title={formatDateTime(img.created_at)} data-testid={`uploaded-at-${img.id}`}>
                            Uploaded {formatDateTime(img.created_at) || "—"}
                          </div>
                          {img.assigned_to && img.assigned_at && (
                            <div className="text-[10px] truncate text-muted-foreground" title={formatDateTime(img.assigned_at)} data-testid={`assigned-at-${img.id}`}>
                              Assigned {formatDateTime(img.assigned_at)}
                            </div>
                          )}
                          {img.submitted_at && ["submitted", "approved", "rejected"].includes(img.review_status) && (
                            <div className="text-[10px] truncate text-muted-foreground" title={formatDateTime(img.submitted_at)} data-testid={`submitted-at-${img.id}`}>
                              Submitted {formatDateTime(img.submitted_at)}
                            </div>
                          )}
                          {img.reviewed_at && ["approved", "rejected"].includes(img.review_status) && (
                            <div className={`text-[10px] truncate ${img.review_status === "approved" ? "text-[#22C55E]" : "text-destructive"}`} title={formatDateTime(img.reviewed_at)} data-testid={`reviewed-at-${img.id}`}>
                              {img.review_status === "approved" ? "Approved" : "Rejected"} {formatDateTime(img.reviewed_at)}
                            </div>
                          )}
                          <div className="text-[10px] text-primary mt-1">
                            {img.is_null ? <span className="text-[#EAB308]" data-testid={`null-badge-${img.id}`}>NULL · no objects</span>
                              : <>{img.annotation_count || 0} annotation{(img.annotation_count || 0) !== 1 ? "s" : ""}</>}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                  {images.length < imgTotal && (
                    <div className="col-span-full flex flex-col items-center gap-2 py-4">
                      <div className="text-xs text-muted-foreground" data-testid="images-loaded-count">Showing {images.length} of {imgTotal}</div>
                      <Button variant="outline" size="sm" onClick={loadMoreImages} disabled={loadingMore}
                        className="rounded-sm border-[#27272A] bg-transparent text-xs uppercase tracking-[0.2em]" data-testid="load-more-images">
                        {loadingMore ? <Loader2 className="w-3 h-3 mr-2 animate-spin" /> : null} Load more
                      </Button>
                    </div>
                  )}
                </div>
              );
            })()}
          </TabsContent>

          <TabsContent value="video">
            <div className="space-y-6">
              <div className="panel p-6">
                <div className="text-[10px] uppercase tracking-[0.3em] text-primary mb-4">// Upload video</div>
                <div className="grid grid-cols-1 gap-4 items-end">
                  <div>
                    <Button
                      onClick={() => videoInputRef.current?.click()}
                      disabled={uploading || !!pendingVideo}
                      className="rounded-sm bg-primary text-black hover:bg-cyan-400 h-10 text-xs uppercase tracking-[0.2em] font-bold w-full"
                      data-testid="video-upload-btn"
                    >
                      <Video className="w-4 h-4 mr-2" /> {uploading ? "Uploading..." : "Select Video"}
                    </Button>
                    <input
                      ref={videoInputRef}
                      type="file"
                      accept="video/mp4,video/quicktime,video/webm,video/x-msvideo"
                      className="hidden"
                      onChange={(e) => uploadVideo(e.target.files?.[0])}
                      data-testid="video-file-input"
                    />
                  </div>
                </div>
                {pendingVideo && (
                  <div className="mt-6 border-t border-[#27272A] pt-6" data-testid="video-pending-card">
                    <div className="font-heading font-medium text-sm truncate mb-3">{pendingVideo.filename}</div>
                    <div className="grid grid-cols-3 gap-4 mb-6">
                      <div><div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Total frames</div><div className="font-heading text-lg" data-testid="video-total-frames">{pendingTotal}</div></div>
                      <div><div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">FPS</div><div className="font-heading text-lg">{pendingFps}</div></div>
                      <div><div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground">Duration</div><div className="font-heading text-lg">{pendingVideo.duration}s</div></div>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 items-start">
                  <div>
                    <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">Extract Mode</Label>
                    <Select value={videoIntervalMode} onValueChange={setVideoIntervalMode}>
                      <SelectTrigger className="rounded-sm bg-transparent border-[#27272A]" data-testid="video-interval-mode">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent className="bg-[#121212] border-[#27272A] rounded-sm">
                        <SelectItem value="frames">Every N frames</SelectItem>
                        <SelectItem value="seconds">Every N seconds</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                  <div>
                    <Label className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2 block">
                      {videoIntervalMode === "seconds" ? "Interval (seconds)" : "Interval (frames)"}
                    </Label>
                    <Input
                      type="number"
                      min={videoIntervalMode === "seconds" ? "0.1" : "1"}
                      step={videoIntervalMode === "seconds" ? "0.5" : "1"}
                      value={videoInterval}
                      onChange={(e) => setVideoInterval(Number(e.target.value) || 1)}
                      className="rounded-sm bg-transparent border-[#27272A] focus-visible:ring-primary"
                      data-testid="video-interval-input"
                    />
                    <div className="text-[10px] text-muted-foreground mt-1">
                      {videoIntervalMode === "seconds"
                        ? `Grab 1 frame every ${videoInterval}s (adapts to video FPS)`
                        : `Grab 1 frame every ${videoInterval} frames`}
                    </div>
                  </div>
                    </div>
                    <div className="mt-6 flex flex-wrap items-center justify-between gap-4">
                      <div className="text-sm" data-testid="video-frame-estimate">
                        You will get <span className="text-primary font-bold">{estimatedFrames}</span> frames
                        <span className="text-muted-foreground"> (1 every {resolvedInterval} frames of {pendingTotal})</span>
                      </div>
                      <div className="flex gap-2">
                        <Button
                          variant="outline"
                          onClick={() => deleteVideo(pendingVideo.id)}
                          disabled={processingVideo}
                          className="rounded-sm border-[#27272A] h-10 text-xs uppercase tracking-[0.2em]"
                          data-testid="video-cancel-btn"
                        >
                          Cancel
                        </Button>
                        <Button
                          onClick={processVideo}
                          disabled={processingVideo || estimatedFrames < 1}
                          className="rounded-sm bg-primary text-black hover:bg-cyan-400 h-10 text-xs uppercase tracking-[0.2em] font-bold"
                          data-testid="video-process-btn"
                        >
                          {processingVideo ? "Starting..." : "Process"}
                        </Button>
                      </div>
                    </div>
                  </div>
                )}
              </div>

              {videos.length === 0 ? (
                <div className="border border-dashed border-[#27272A] p-16 text-center">
                  <Film className="w-10 h-10 text-muted-foreground mx-auto mb-6" strokeWidth={1.5} />
                  <h3 className="font-heading text-xl mb-2">No videos uploaded</h3>
                  <p className="text-sm text-muted-foreground">Upload a video and frames will be extracted automatically.</p>
                </div>
              ) : (
                <div className="border-t border-[#27272A]">
                  {videos.map((v) => {
                    const isProcessing = v.status === "processing" || v.status === "queued";
                    const pct = v.total_frames > 0 ? Math.min(100, Math.round((v.processed_frames / v.total_frames) * 100)) : (v.status === "completed" ? 100 : 0);
                    return (
                      <div key={v.id} className="border-b border-[#27272A] p-4 flex flex-wrap items-center justify-between gap-4" data-testid={`video-row-${v.id}`}>
                        <div className="flex items-center gap-4 flex-1 min-w-0">
                          <div className="w-9 h-9 bg-[#1C1C1C] border border-[#27272A] flex items-center justify-center">
                            {isProcessing ? <Loader2 className="w-4 h-4 text-primary animate-spin" /> : <Film className="w-4 h-4 text-primary" />}
                          </div>
                          <div className="flex-1 min-w-0">
                            <div className="font-heading font-medium text-sm truncate">{v.filename}</div>
                            <div className="text-xs text-muted-foreground">
                              {v.status === "ready"
                                ? `${v.total_frames} frames · not processed yet`
                                : `${v.extracted_count} frame${v.extracted_count !== 1 ? "s" : ""} extracted · every ${v.resolved_interval_frames || v.interval_frames} frames · ${v.status}`}
                            </div>
                            {v.created_at && (
                              <div className="text-xs text-muted-foreground" data-testid={`video-uploaded-at-${v.id}`}>
                                Uploaded {formatDateTime(v.created_at)}
                              </div>
                            )}
                            {isProcessing && (
                              <div className="mt-2 h-1 bg-[#27272A] max-w-md">
                                <div className="h-full bg-primary transition-all" style={{ width: `${pct}%` }} data-testid={`video-progress-${v.id}`} />
                              </div>
                            )}
                          </div>
                        </div>
                        <button
                          onClick={() => deleteVideo(v.id)}
                          className="text-muted-foreground hover:text-destructive transition-colors"
                          data-testid={`delete-video-${v.id}`}
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </TabsContent>

          <TabsContent value="queue">
            <div className="panel p-6" data-testid="al-queue-panel">
              <div className="flex items-start justify-between mb-4">
                <div>
                  <div className="text-[10px] uppercase tracking-[0.3em] text-primary mb-1">// Active learning</div>
                  <h3 className="font-heading text-lg mb-1">Most Uncertain Images First</h3>
                  <p className="text-xs text-muted-foreground">
                    {alQueue?.has_active_model
                      ? "Ranked by model uncertainty — labeling these first gives the biggest accuracy gain."
                      : "No active trained model. Queue prioritizes unlabeled images. Train a model to enable uncertainty scoring."}
                  </p>
                </div>
                <Button
                  onClick={loadALQueue}
                  variant="outline"
                  size="sm"
                  disabled={alLoading}
                  className="rounded-sm border-[#27272A] text-xs uppercase tracking-[0.2em]"
                  data-testid="al-queue-refresh-btn"
                >
                  {alLoading ? <Loader2 className="w-3 h-3 animate-spin mr-2" /> : <TrendingUp className="w-3 h-3 mr-2" />}
                  Refresh
                </Button>
              </div>

              {!alQueue && !alLoading && (
                <div className="text-sm text-muted-foreground py-8 text-center">Click Refresh to load queue</div>
              )}

              {alQueue && alQueue.items.length === 0 && (
                <div className="text-sm text-muted-foreground py-8 text-center">No images available for labeling</div>
              )}

              {alQueue && alQueue.items.length > 0 && (
                <div className="space-y-2" data-testid="al-queue-list">
                  <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-2">
                    {alQueue.total_candidates} candidates · showing top {alQueue.items.length}
                  </div>
                  {alQueue.items.map((it, i) => (
                    <div
                      key={it.image_id}
                      onClick={() => navigate(`/projects/${pid}/annotate/${it.image_id}`)}
                      className="flex items-center gap-4 p-3 border border-[#27272A] hover:border-primary bg-[#0a0a0a] cursor-pointer transition-colors"
                      data-testid={`al-queue-item-${i}`}
                    >
                      <div className="text-primary font-mono text-xs w-6">{i + 1}</div>
                      <img
                        src={fileUrl(it.storage_path)}
                        alt={it.filename}
                        className="w-16 h-16 object-cover border border-[#27272A]"
                      />
                      <div className="flex-1 min-w-0">
                        <div className="text-sm font-mono truncate">{it.filename}</div>
                        <div className="text-[10px] text-muted-foreground uppercase tracking-[0.2em] mt-1">
                          {it.review_status} · {it.annotation_count} annotations · {it.reason.replace(/_/g, " ")}
                        </div>
                      </div>
                      <div className="flex-shrink-0 w-24">
                        <div className="text-[10px] uppercase tracking-[0.2em] text-muted-foreground mb-1">Uncertainty</div>
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-1.5 bg-[#1C1C1C]">
                            <div
                              className="h-full bg-primary"
                              style={{ width: `${it.uncertainty * 100}%` }}
                            />
                          </div>
                          <div className="text-xs font-mono text-primary" data-testid={`al-uncertainty-${i}`}>
                            {Math.round(it.uncertainty * 100)}
                          </div>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </TabsContent>
        </Tabs>
      </main>
      {canManage && (
        <DuplicatesDialog pid={pid} open={dupesOpen} onOpenChange={setDupesOpen} canDelete={canManage} onChanged={load} />
      )}
      {canManage && (
        <ImportDatasetDialog pid={pid} open={importOpen} onOpenChange={setImportOpen} project={project} onChanged={load} />
      )}
    </div>
  );
}
