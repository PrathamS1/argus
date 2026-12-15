"use client";

import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { driver } from "driver.js";
import "driver.js/dist/driver.css";
import {
  ChevronDown,
  ChevronRight,
  CornerDownRight,
  GitBranch,
  HelpCircle,
  Upload,
} from "lucide-react";
import { AmendmentsPanel } from "@/components/AmendmentsPanel";
import { fetchJson } from "@/lib/api";

type GraphStatus = "expanded" | "no_links" | "offline";

const GRAPH_STATUS_TEXT: Record<GraphStatus, string> = {
  expanded: "Added by following contract links",
  no_links: "No linked clauses to add for this question",
  offline: "Graph unavailable. Text search only",
};

interface AgreementSummary {
  agreement_id: string;
  doc_id: string;
  title: string;
  source: string;
  section_count: number;
  clause_count: number;
  defined_term_count: number;
  cross_ref_count: number;
  graph_ingested: boolean;
  structure_warning: string | null;
  amendment_count: number;
}

interface DefinitionUsage {
  source_id: string;
  section_num: string;
  text: string;
}

interface DefinitionEntry {
  term_id: string;
  name: string;
  definition_kind: string;
  definition_clause_id: string;
  definition_section: string;
  definition_text: string;
  usage_count: number;
  usages: DefinitionUsage[];
}

interface SectionClause {
  source_id: string;
  clause_index: number;
  text: string;
}

interface SectionDetail {
  section_id: string;
  section_num: string;
  title: string;
  clause_count: number;
  clauses: SectionClause[];
}

interface AgreementDetail extends AgreementSummary {
  sections: SectionDetail[];
  definitions: DefinitionEntry[];
}

interface PassageItem {
  source_id: string;
  section_num: string;
  text: string;
  score: number;
  origin: string;
  path: string | null;
}

interface ReportItem {
  hypothesis_id: string;
  short_desc: string;
  hypothesis: string;
  answer: string;
  rationale: string;
  cited_source_ids: string[];
  cached: boolean;
  cost_usd: number;
  retrieval_ms: number;
  graph_ms: number;
  graph_paths: string[];
  passages: PassageItem[];
}

interface ReportResponse {
  agreement_id: string;
  title: string;
  model_id: string;
  hypotheses_count: number;
  cached_hits: number;
  live_cost_usd: number;
  graph_active: boolean;
  items: ReportItem[];
}

interface CompareResponse {
  agreement_id: string;
  question: string;
  mode: string;
  model_id: string;
  graph_active: boolean;
  graph_status: GraphStatus;
  added_by_graph_ids: string[];
  superseded_ids: string[];
  vector: {
    answer: string;
    retrieval_ms: number;
    graph_ms: number;
    total_tokens: number;
    passages: PassageItem[];
  };
  ours: {
    answer: string;
    retrieval_ms: number;
    graph_ms: number;
    total_tokens: number;
    graph_paths: string[];
    passages: PassageItem[];
  };
}

interface AskResponse {
  graph_status: GraphStatus;
  agreement_id: string;
  question: string;
  answer: string;
  mode: string;
  model_id: string;
  retrieval_ms: number;
  graph_ms: number;
  total_tokens: number;
  graph_paths: string[];
  passages: PassageItem[];
}

interface HealthResponse {
  status: string;
  hydradb: boolean;
  namespace: string;
  model_id: string;
  live_llm_configured: boolean;
}

type WorkspaceTab = "compare" | "report" | "amendments" | "definitions" | "reader";

const PRESET_QUESTIONS = [
  "Can Receiving Party share Confidential Information with employees or advisors?",
  "Must Receiving Party notify Disclosing Party upon compelled disclosure?",
  "What happens to Confidential Information upon termination of the Agreement?",
];

const AMENDMENT_QUESTION = "How many years do obligations survive termination?";

const SAMPLE_UPLOAD_TEXT = `MUTUAL NON-DISCLOSURE AGREEMENT

Section 1. Definitions.
(a) "Confidential Information" means all non-public technical, financial, business, or orally conveyed information disclosed by Disclosing Party, provided oral disclosures are summarized within thirty (30) days.
(b) "Permitted Purpose" means evaluating a potential commercial partnership.

Section 2. Confidentiality and Restrictions.
Subject to Section 3, Receiving Party shall use Confidential Information solely for the Permitted Purpose, may share it with employees and advisors bound by confidentiality, and shall not reverse engineer any prototypes.

Section 3. Compelled Disclosure and Survival.
If required by law or judicial process, Receiving Party shall provide prompt prior written notice to Disclosing Party. Upon termination, Receiving Party shall return or destroy Confidential Information, except for one archival copy retained for legal compliance. Obligations survive for three (3) years.`;

export function PlaygroundClient() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [waking, setWaking] = useState(false);
  const [agreements, setAgreements] = useState<AgreementSummary[]>([]);
  const [activeId, setActiveId] = useState<string>("");
  const [detail, setDetail] = useState<AgreementDetail | null>(null);
  const [tab, setTab] = useState<WorkspaceTab>("compare");
  const [asOf, setAsOf] = useState("");

  // Upload state
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadTitle, setUploadTitle] = useState("");
  const [uploadText, setUploadText] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string>("");
  const [uploading, setUploading] = useState(false);

  // Compare / Ask state
  const [question, setQuestion] = useState(PRESET_QUESTIONS[0]);
  const [compareMode, setCompareMode] = useState(true);
  const [useLiveAsk, setUseLiveAsk] = useState(true);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string>("");
  const [compareResult, setCompareResult] = useState<CompareResponse | null>(null);
  const [askResult, setAskResult] = useState<AskResponse | null>(null);

  // Report state
  const [report, setReport] = useState<ReportResponse | null>(null);
  const [reportLoading, setReportLoading] = useState(false);
  const [reportError, setReportError] = useState("");
  const [liveProgress, setLiveProgress] = useState("");
  const [scoringHypId, setScoringHypId] = useState<string | null>(null);
  const [openDrawers, setOpenDrawers] = useState<Record<string, boolean>>({});
  const reportStopRef = useRef(false);

  // Definition Explorer & Document Reader state
  const [defFilter, setDefFilter] = useState("");
  const [selectedTermId, setSelectedTermId] = useState<string>("");
  const [highlightedClauseId, setHighlightedClauseId] = useState<string>("");
  const tourAutoStartedRef = useRef(false);

  const selectAgreement = useCallback(async (id: string) => {
    reportStopRef.current = true;
    setActiveId(id);
    setCompareResult(null);
    setAskResult(null);
    setReport(null);
    setLiveProgress("");
    setOpenDrawers({});
    setHighlightedClauseId("");
    setAsOf("");
    try {
      const d = await fetchJson<AgreementDetail>(`/api/agreements/${encodeURIComponent(id)}`);
      setDetail(d);
      setSelectedTermId(d.definitions[0]?.term_id || "");
    } catch {
      setDetail(null);
    }
  }, []);

  const jumpToClause = useCallback((sourceId: string) => {
    setHighlightedClauseId(sourceId);
    setTab("reader");
  }, []);

  useEffect(() => {
    if (tab !== "reader" || !highlightedClauseId) return;
    const id = requestAnimationFrame(() => {
      document.getElementById(`clause-${highlightedClauseId}`)?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    });
    return () => cancelAnimationFrame(id);
  }, [tab, highlightedClauseId]);

  const loadAll = useCallback(
    async (preferId?: string) => {
      const slow = setTimeout(() => setWaking(true), 1200);
      try {
        const [h, list] = await Promise.all([
          fetchJson<HealthResponse>("/healthz"),
          fetchJson<{ agreements: AgreementSummary[] }>("/api/agreements"),
        ]);
        clearTimeout(slow);
        setWaking(false);
        setHealth(h);
        const items = list.agreements || [];
        setAgreements(items);
        const target =
          (preferId && items.some((a) => a.agreement_id === preferId) && preferId) ||
          items[0]?.agreement_id ||
          "";
        if (target) {
          await selectAgreement(target);
        }
      } catch {
        clearTimeout(slow);
        setWaking(false);
      }
    },
    [selectAgreement]
  );

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function changeAsOf(value: string) {
    setAsOf(value);
    setCompareResult(null);
    setAskResult(null);
    setAskError("");
    try {
      const query = value ? `?as_of=${value}` : "";
      setDetail(
        await fetchJson<AgreementDetail>(
          `/api/agreements/${encodeURIComponent(activeId)}${query}`
        )
      );
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Could not load that date");
    }
  }

  async function handleDelete(id: string) {
    try {
      await fetchJson(`/api/agreements/${encodeURIComponent(id)}`, { method: "DELETE" });
      await loadAll();
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Could not delete");
    }
  }

  async function openAmendmentExample() {
    const sample = await fetchJson<{ agreement: string; amendment: string }>(
      "/api/samples/amendment"
    );
    const json = { "Content-Type": "application/json" };
    const { agreement } = await fetchJson<{ agreement: AgreementSummary }>(
      "/api/agreements/upload",
      {
        method: "POST",
        headers: json,
        body: JSON.stringify({ title: "Apex / Meridian NDA (example)", text: sample.agreement }),
      }
    );
    await fetchJson(`/api/agreements/${encodeURIComponent(agreement.agreement_id)}/amendments`, {
      method: "POST",
      headers: json,
      body: JSON.stringify({ text: sample.amendment, title: "First Amendment" }),
    });
    await loadAll(agreement.agreement_id);
    setQuestion(AMENDMENT_QUESTION);
    setTab("amendments");
  }

  async function handleRunQuery(e: React.FormEvent) {
    e.preventDefault();
    if (!activeId || !question.trim()) return;
    setAsking(true);
    setAskError("");
    try {
      if (compareMode) {
        const res = await fetchJson<CompareResponse>(
          `/api/agreements/${encodeURIComponent(activeId)}/compare`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question, live: useLiveAsk, as_of: asOf || null }),
          }
        );
        setCompareResult(res);
        setAskResult(null);
      } else {
        const res = await fetchJson<AskResponse>(
          `/api/agreements/${encodeURIComponent(activeId)}/ask`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ question, live: useLiveAsk, as_of: asOf || null }),
          }
        );
        setAskResult(res);
        setCompareResult(null);
      }
    } catch (err) {
      setAskError(err instanceof Error ? err.message : "Query failed");
    } finally {
      setAsking(false);
    }
  }

  async function handleRunReport(live: boolean) {
    if (!activeId) return;
    reportStopRef.current = false;
    setReportLoading(true);
    setReportError("");
    setLiveProgress("");
    try {
      const baseRes = await fetchJson<ReportResponse>(
        `/api/agreements/${encodeURIComponent(activeId)}/report`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ live: false }),
        }
      );
      setReport(baseRes);
      const firstWithPath = baseRes.items.find((i) => i.graph_paths.length > 0);
      if (firstWithPath) {
        setOpenDrawers({ [firstWithPath.hypothesis_id]: true });
      }

      if (!live) return;

      const uncached = baseRes.items.filter((i) => i.answer === "Uncached");
      let working = baseRes;
      for (let idx = 0; idx < uncached.length; idx++) {
        if (reportStopRef.current) break;
        const target = uncached[idx];
        setScoringHypId(target.hypothesis_id);
        setLiveProgress(`Scoring live ${idx + 1}/${uncached.length} (${target.short_desc})...`);
        const updatedRow = await fetchJson<ReportItem>(
          `/api/agreements/${encodeURIComponent(activeId)}/report/${encodeURIComponent(
            target.hypothesis_id
          )}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ live: true }),
          }
        );
        const nextItems = working.items.map((row) =>
          row.hypothesis_id === updatedRow.hypothesis_id ? updatedRow : row
        );
        const nextCached = nextItems.filter((r) => r.cached).length;
        const nextCost = nextItems.reduce(
          (acc, r) => acc + (r.cached ? 0 : Number(r.cost_usd || 0)),
          0
        );
        working = {
          ...working,
          cached_hits: nextCached,
          live_cost_usd: Number(nextCost.toFixed(6)),
          items: nextItems,
        };
        setReport(working);
      }
    } catch (err) {
      setReportError(err instanceof Error ? err.message : "Report failed");
    } finally {
      setScoringHypId(null);
      setLiveProgress("");
      setReportLoading(false);
    }
  }

  async function handleScoreOne(hypothesisId: string) {
    if (!activeId) return;
    setScoringHypId(hypothesisId);
    setReportError("");
    try {
      const updatedRow = await fetchJson<ReportItem>(
        `/api/agreements/${encodeURIComponent(activeId)}/report/${encodeURIComponent(
          hypothesisId
        )}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ live: true }),
        }
      );
      setReport((prev) => {
        if (!prev) return prev;
        const nextItems = prev.items.map((row) =>
          row.hypothesis_id === updatedRow.hypothesis_id ? updatedRow : row
        );
        return {
          ...prev,
          cached_hits: nextItems.filter((r) => r.cached).length,
          live_cost_usd: Number(
            nextItems
              .reduce((acc, r) => acc + (r.cached ? 0 : Number(r.cost_usd || 0)), 0)
              .toFixed(6)
          ),
          items: nextItems,
        };
      });
    } catch (err) {
      setReportError(err instanceof Error ? err.message : "Live scoring failed");
    } finally {
      setScoringHypId(null);
    }
  }

  async function handleUploadSubmit(e: React.FormEvent) {
    e.preventDefault();
    setUploading(true);
    setUploadNotice("Reading clauses and links...");
    try {
      let data: { agreement: AgreementSummary };
      if (uploadFile) {
        const form = new FormData();
        form.append("title", uploadTitle.trim());
        form.append("file", uploadFile);
        data = await fetchJson("/api/agreements/upload", { method: "POST", body: form });
      } else {
        data = await fetchJson("/api/agreements/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ title: uploadTitle.trim(), text: uploadText }),
        });
      }
      const created = data.agreement;
      setUploadNotice(
        created.structure_warning || `Added "${created.title}".`
      );
      setUploadFile(null);
      setUploadOpen(false);
      await loadAll(created.agreement_id);
      setTab("compare");
    } catch (err) {
      setUploadNotice(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  const filteredDefs = (detail?.definitions || []).filter((d) =>
    d.name.toLowerCase().includes(defFilter.toLowerCase())
  );
  const activeDef =
    filteredDefs.find((d) => d.term_id === selectedTermId) || filteredDefs[0] || null;

  const startTour = useCallback(() => {
    setTab("compare");
    const tour = driver({
      showProgress: true,
      animate: true,
      onDestroyed: () => {
        try {
          window.localStorage.setItem("argus_playground_tour_v1", "1");
        } catch {
          // Ignore storage errors in restricted browsing contexts.
        }
      },
      steps: [
        {
          element: "#tour-agreements",
          popover: {
            title: "1. Pick a contract",
            description:
              "Start with any sample NDA here, or switch contracts anytime.",
          },
        },
        {
          element: "#tour-upload-btn",
          popover: {
            title: "2. Or upload your own file",
            description:
              "Upload a digital .pdf, plain text, or HTML contract — or load our built-in sample NDA.",
          },
        },
        {
          element: "#tour-tabs",
          popover: {
            title: "3. Five ways to inspect",
            description:
              "Ask questions, run a 17-point NDA check, apply amendments, look up defined terms, or read the full contract.",
          },
        },
        {
          element: "#tour-compare-form",
          popover: {
            title: "4. Ask a question",
            description:
              "Pick a sample question or type your own. Keep the comparison box checked to see both methods side by side.",
          },
        },
        {
          element: "#tour-run-btn",
          popover: {
            title: "5. Run the check",
            description:
              "Finds matching clauses, follows linked definitions, and shows exact clickable citations.",
          },
        },
      ],
    });
    tour.drive();
  }, []);

  useEffect(() => {
    if (tourAutoStartedRef.current || agreements.length === 0) return;
    try {
      if (window.localStorage.getItem("argus_playground_tour_v1") === "1") {
        tourAutoStartedRef.current = true;
        return;
      }
    } catch {
      // Ignore storage access errors.
    }
    tourAutoStartedRef.current = true;
    const timer = window.setTimeout(() => {
      startTour();
    }, 450);
    return () => window.clearTimeout(timer);
  }, [agreements.length, startTour]);

  return (
    <div className="page-gutter pb-16 pt-10">
      <div className="grid grid-cols-1 gap-6 border-b border-[var(--rule)] pb-8 lg:grid-cols-12 lg:items-end">
        <div className="lg:col-span-6">
          <h1 className="type-section-heading text-[var(--ink)]">
            Try Argus on any contract.
          </h1>
        </div>
        <div className="flex flex-col gap-3 lg:col-span-5 lg:col-start-8 lg:items-end lg:text-right">
          <p className="type-lead max-w-[46ch] text-[var(--ink-muted)]">
            Ask questions, apply amendments, and see exactly which clauses each answer came from.
          </p>
          <div className="flex flex-wrap items-center justify-end gap-4">
            <span className="font-mono-code text-[0.78rem] text-[var(--ink-muted)]">
              {health
                ? `Database: ${health.hydradb ? "connected" : "fallback mode"} · AI: ${health.model_id}`
                : waking
                  ? "Waking server..."
                  : "Checking server..."}
            </span>
            <button
              type="button"
              onClick={startTour}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-[9px] border border-[var(--cobalt)] bg-[var(--cobalt-tint)] px-3 py-1.5 font-heading text-[0.84rem] font-medium text-[var(--cobalt)] transition-colors hover:bg-[var(--cobalt)] hover:text-[#FAF9F5]"
            >
              <HelpCircle className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Start tour</span>
            </button>
          </div>
        </div>
      </div>

      <div className="mt-8 grid grid-cols-1 gap-8 lg:grid-cols-12 lg:items-start">
        {/* Left rail: Agreements + Upload */}
        <aside id="tour-agreements" className="space-y-6 lg:col-span-4">
          <div className="flex items-center justify-between border-b border-[var(--rule)] pb-3">
            <h2 className="font-heading text-[0.95rem] font-medium text-[var(--ink)]">
              Agreements ({agreements.length})
            </h2>
            <button
              id="tour-upload-btn"
              type="button"
              onClick={() => setUploadOpen((v) => !v)}
              className="inline-flex cursor-pointer items-center gap-1.5 rounded-[9px] border border-[var(--rule)] bg-[var(--bg-surface)] px-3 py-1.5 font-heading text-[0.82rem] font-medium text-[var(--ink)] hover:border-[var(--cobalt)] hover:text-[var(--cobalt)]"
            >
              <Upload className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{uploadOpen ? "Close upload" : "Upload NDA"}</span>
            </button>
          </div>

          {uploadOpen && (
            <form
              onSubmit={handleUploadSubmit}
              className="space-y-3 rounded-[10px] border border-[var(--cobalt-bright)] bg-[var(--bg-surface)] p-4"
            >
              <div className="flex items-center justify-between">
                <span className="font-heading text-[0.9rem] font-medium text-[var(--ink)]">
                  Upload a contract
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setUploadTitle("Acme / Meridian Sample NDA");
                    setUploadText(SAMPLE_UPLOAD_TEXT);
                  }}
                  className="text-link-quiet text-[0.8rem]"
                >
                  Load sample NDA
                </button>
              </div>
              <input
                type="text"
                value={uploadTitle}
                onChange={(e) => setUploadTitle(e.target.value)}
                placeholder="Agreement title"
                className="w-full rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] px-3 py-2 text-[0.88rem]"
              />
              <input
                type="file"
                accept=".pdf,.txt,.html,.htm,.md"
                onChange={(e) => setUploadFile(e.target.files?.[0] || null)}
                className="w-full text-[0.82rem] text-[var(--ink-muted)]"
              />
              <textarea
                rows={5}
                value={uploadText}
                onChange={(e) => setUploadText(e.target.value)}
                placeholder="Paste plain text or EDGAR HTML (or attach a .pdf above)..."
                className="w-full rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] px-3 py-2 text-[0.85rem]"
              />
              <p className="type-small text-[var(--ink-muted)]">
                Only this browser can see your upload. It is removed after two hours without use.
                Questions are sent to a third-party AI provider, so don&apos;t upload confidential
                contracts.
              </p>
              <button type="submit" disabled={uploading} className="btn-primary w-full justify-center">
                {uploading ? "Uploading..." : "Upload"}
              </button>
              {uploadNotice && (
                <p className="type-small text-[var(--ink-muted)]">{uploadNotice}</p>
              )}
            </form>
          )}

          <div className="space-y-2">
            {agreements.map((ag) => {
              const selected = ag.agreement_id === activeId;
              return (
                <div key={ag.agreement_id}>
                <button
                  type="button"
                  onClick={() => selectAgreement(ag.agreement_id)}
                  className={`w-full cursor-pointer rounded-[10px] border p-3.5 text-left transition-colors ${
                    selected
                      ? "border-[var(--cobalt)] bg-[var(--cobalt-tint)]/45"
                      : "border-[var(--rule)] bg-[var(--bg-surface)] hover:border-[var(--ink-muted)]"
                  }`}
                >
                  <p className="font-heading text-[0.92rem] font-medium text-[var(--ink)]">
                    {ag.title}
                  </p>
                  <p className="font-mono-code mt-1 text-[0.76rem] text-[var(--ink-muted)]">
                    {ag.section_count} sec · {ag.clause_count} clauses · {ag.defined_term_count}{" "}
                    terms · {ag.source === "upload" ? "yours" : "sample"}
                    {ag.amendment_count > 0 && ` · ${ag.amendment_count} amended`}
                  </p>
                </button>
                {ag.source === "upload" && (
                  <button
                    type="button"
                    onClick={() => handleDelete(ag.agreement_id)}
                    aria-label={`Delete ${ag.title}`}
                    className="text-link-quiet mt-1 cursor-pointer text-[0.78rem]"
                  >
                    Delete
                  </button>
                )}
                </div>
              );
            })}
          </div>
        </aside>

        {/* Right workspace */}
        <section className="lg:col-span-8">
          <div className="border-b border-[var(--rule)] pb-4">
            <h2 className="type-item-heading text-[var(--ink)]">
              {detail?.title || "Select an agreement"}
            </h2>
            {detail && (
              <p className="font-mono-code mt-1 text-[0.78rem] text-[var(--ink-muted)]">
                {detail.section_count} sections · {detail.defined_term_count} defined terms ·{" "}
                {detail.cross_ref_count} cross-references
                {!detail.graph_ingested && " · graph unavailable"}
              </p>
            )}
            {detail?.structure_warning && (
              <p className="mt-3 rounded-[9px] border border-[var(--rule)] bg-[var(--bg-paper-soft)] p-3 text-[0.86rem] text-[var(--ink)]">
                {detail.structure_warning}
              </p>
            )}
            {detail && detail.amendment_count > 0 && (
              <div className="mt-4 flex flex-wrap items-center gap-3 text-[0.86rem]">
                <label className="inline-flex items-center gap-2 text-[var(--ink)]">
                  <span>Show contract as of</span>
                  <input
                    type="date"
                    value={asOf}
                    onChange={(e) => changeAsOf(e.target.value)}
                    className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-surface)] px-2.5 py-1.5"
                  />
                </label>
                {asOf ? (
                  <button
                    type="button"
                    onClick={() => changeAsOf("")}
                    className="text-link-quiet cursor-pointer"
                  >
                    Back to today
                  </button>
                ) : (
                  <span className="text-[var(--ink-muted)]">Showing today</span>
                )}
              </div>
            )}

            <div id="tour-tabs" className="mt-5 flex flex-wrap gap-6" role="tablist">
              {(
                [
                  ["compare", "Ask & Compare"],
                  ["report", "17-Point Check"],
                  ["amendments", "Amendments"],
                  ["definitions", `Definitions (${detail?.defined_term_count || 0})`],
                  ["reader", `Full Contract (${detail?.clause_count || 0})`],
                ] as const
              ).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={tab === id}
                  onClick={() => setTab(id)}
                  className={`cursor-pointer pb-2 font-heading text-[0.9375rem] transition-colors ${
                    tab === id
                      ? "border-b-2 border-[var(--cobalt)] font-medium text-[var(--ink)]"
                      : "text-[var(--ink-muted)] hover:text-[var(--ink)]"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>

          {/* Tab 1: Live Vector-vs-Argus Comparison & Ask */}
          {tab === "compare" && (
            <div className="mt-6 space-y-6">
              <div className="flex flex-wrap gap-2">
                {PRESET_QUESTIONS.map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => setQuestion(q)}
                    className="cursor-pointer rounded-[9px] border border-[var(--rule)] bg-[var(--bg-surface)] px-3 py-1.5 text-left text-[0.82rem] text-[var(--ink-muted)] hover:border-[var(--cobalt)] hover:text-[var(--ink)]"
                  >
                    {q}
                  </button>
                ))}
              </div>

              <form id="tour-compare-form" onSubmit={handleRunQuery} className="space-y-3">
                <textarea
                  rows={3}
                  value={question}
                  onChange={(e) => setQuestion(e.target.value)}
                  placeholder="Ask any question about the selected agreement..."
                  className="w-full rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] p-3.5 text-[0.95rem] text-[var(--ink)]"
                />
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="flex flex-wrap gap-5 text-[0.86rem] text-[var(--ink-muted)]">
                    <label className="inline-flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={compareMode}
                        onChange={(e) => setCompareMode(e.target.checked)}
                      />
                      <span>Compare with standard AI search</span>
                    </label>
                    <label className="inline-flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={useLiveAsk}
                        onChange={(e) => setUseLiveAsk(e.target.checked)}
                      />
                      <span>Use live AI answer (shows matching clauses if off)</span>
                    </label>
                  </div>

                  <button
                    id="tour-run-btn"
                    type="submit"
                    disabled={asking || !activeId}
                    className="btn-primary"
                  >
                    {asking ? "Checking contract..." : "Ask Argus"}
                  </button>
                </div>
              </form>

              {!compareResult && !askResult && !asking && (
                <div className="rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] p-5">
                  <p className="font-heading text-[0.95rem] font-medium text-[var(--ink)]">
                    Quick start
                  </p>
                  <div className="mt-2 grid grid-cols-1 gap-3 text-[0.86rem] text-[var(--ink-muted)] sm:grid-cols-3">
                    <p>
                      <strong className="font-mono-code text-[var(--cobalt)]">01</strong> Pick a
                      sample NDA on the left or upload a .pdf / .txt file.
                    </p>
                    <p>
                      <strong className="font-mono-code text-[var(--cobalt)]">02</strong> Click{" "}
                      <span className="text-[var(--ink)]">Ask Argus</span> to compare standard AI
                      search vs Argus side-by-side.
                    </p>
                    <p>
                      <strong className="font-mono-code text-[var(--cobalt)]">03</strong> Click any
                      clause ID to jump right to it in Full Contract.
                    </p>
                  </div>
                </div>
              )}

              {askError && (
                <p className="rounded-[9px] border border-[var(--rule)] bg-[var(--bg-paper-soft)] p-3 text-[0.88rem] text-[var(--ink)]">
                  {askError}
                </p>
              )}

              {compareResult && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-y border-[var(--rule)] py-3 font-mono-code text-[0.8rem] text-[var(--ink-muted)]">
                    <span>
                      Mode: {compareResult.mode} ({compareResult.model_id})
                    </span>
                    <span className="text-[var(--cobalt)]">
                      {GRAPH_STATUS_TEXT[compareResult.graph_status]}
                      {compareResult.added_by_graph_ids.length > 0 &&
                        `: ${compareResult.added_by_graph_ids.length}`}
                    </span>
                  </div>

                  <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                    {/* Vector column */}
                    <div className="rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] p-4">
                      <div className="flex items-center justify-between border-b border-[var(--rule)] pb-2.5">
                        <span className="font-heading text-[0.95rem] font-medium text-[var(--ink-muted)]">
                          Standard AI search
                        </span>
                        <span className="font-mono-code text-[0.76rem] text-[var(--ink-muted)]">
                          {compareResult.vector.retrieval_ms} ms ·{" "}
                          {compareResult.vector.total_tokens} tok
                        </span>
                      </div>
                      <p className="mt-3 whitespace-pre-wrap text-[0.88rem] leading-[1.55] text-[var(--ink-muted)]">
                        {compareResult.vector.answer}
                      </p>
                      <div className="mt-4 space-y-2.5">
                        {compareResult.vector.passages.map((p) => (
                          <div
                            key={p.source_id}
                            className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] p-3 text-[0.82rem]"
                          >
                            <div className="font-mono-code flex justify-between text-[0.74rem] text-[var(--ink-muted)]">
                              <button
                                type="button"
                                onClick={() => jumpToClause(p.source_id)}
                                title="Open in Document Reader"
                                className="cursor-pointer text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                              >
                                {p.source_id} · Sec {p.section_num}
                              </button>
                              <span>
                                {compareResult.superseded_ids.includes(p.source_id)
                                  ? "Not in force on this date"
                                  : p.score.toFixed(3)}
                              </span>
                            </div>
                            <p className="mt-1.5 text-[var(--ink)]">{p.text}</p>
                          </div>
                        ))}
                      </div>
                    </div>

                    {/* Argus column */}
                    <div className="rounded-[10px] border border-[var(--cobalt)] bg-[var(--bg-surface)] p-4">
                      <div className="flex items-center justify-between border-b border-[var(--rule)] pb-2.5">
                        <span className="inline-flex items-center gap-1.5 font-heading text-[0.95rem] font-medium text-[var(--cobalt)]">
                          <GitBranch className="h-4 w-4" aria-hidden="true" />
                          <span>Argus (follows contract links)</span>
                        </span>
                        <span className="font-mono-code text-[0.76rem] text-[var(--cobalt)]">
                          {compareResult.ours.retrieval_ms} + {compareResult.ours.graph_ms} ms ·{" "}
                          {compareResult.ours.total_tokens} tok
                        </span>
                      </div>

                      {compareResult.ours.graph_paths.length > 0 && (
                        <div className="mt-3 space-y-1.5">
                          {compareResult.ours.graph_paths.map((gp) => (
                            <div
                              key={gp}
                              className="flex items-center gap-1.5 rounded-[7px] bg-[var(--cobalt-tint)] px-2.5 py-1.5 font-mono-code text-[0.75rem] text-[var(--cobalt)]"
                            >
                              <CornerDownRight className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                              <span>{gp}</span>
                            </div>
                          ))}
                        </div>
                      )}

                      <p className="mt-3 whitespace-pre-wrap text-[0.88rem] leading-[1.55] text-[var(--ink)]">
                        {compareResult.ours.answer}
                      </p>

                      <div className="mt-4 space-y-2.5">
                        {compareResult.ours.passages.map((p) => {
                          const addedByGraph = compareResult.added_by_graph_ids.includes(
                            p.source_id
                          );
                          return (
                            <div
                              key={p.source_id}
                              className={`rounded-[8px] border p-3 text-[0.82rem] ${
                                addedByGraph
                                  ? "border-[var(--cobalt-bright)] bg-[#EEF3FF]"
                                  : "border-[var(--rule)] bg-[var(--bg-paper)]"
                              }`}
                            >
                              <div className="font-mono-code flex flex-wrap justify-between gap-2 text-[0.74rem]">
                                <button
                                  type="button"
                                  onClick={() => jumpToClause(p.source_id)}
                                  title="Open in Document Reader"
                                  className="cursor-pointer text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                                >
                                  {p.source_id} · Sec {p.section_num}
                                </button>
                                <span className="text-[var(--cobalt)]">
                                  {addedByGraph ? "added via link" : p.origin} (
                                  {p.score.toFixed(3)})
                                </span>
                              </div>
                              <p className="mt-1.5 text-[var(--ink)]">{p.text}</p>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </div>
                </div>
              )}

              {askResult && (
                <div className="rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] p-5">
                  <div className="flex flex-wrap justify-between gap-2 border-b border-[var(--rule)] pb-3 font-mono-code text-[0.78rem] text-[var(--ink-muted)]">
                    <span>
                      Mode: {askResult.mode} ({askResult.model_id})
                    </span>
                    <span>
                      {GRAPH_STATUS_TEXT[askResult.graph_status]} · search{" "}
                      {askResult.retrieval_ms} ms + graph {askResult.graph_ms} ms
                    </span>
                  </div>
                  {askResult.graph_paths.length > 0 && (
                    <div className="mt-3 space-y-1.5">
                      {askResult.graph_paths.map((gp) => (
                        <div
                          key={gp}
                          className="rounded-[7px] bg-[var(--cobalt-tint)] px-3 py-1.5 font-mono-code text-[0.75rem] text-[var(--cobalt)]"
                        >
                          {gp}
                        </div>
                      ))}
                    </div>
                  )}
                  <p className="mt-4 whitespace-pre-wrap text-[0.94rem] leading-[1.6] text-[var(--ink)]">
                    {askResult.answer}
                  </p>
                  <div className="mt-4 space-y-2">
                    {askResult.passages.map((p) => (
                      <div
                        key={p.source_id}
                        className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] p-3 text-[0.82rem]"
                      >
                        <button
                          type="button"
                          onClick={() => jumpToClause(p.source_id)}
                          title="Open in Document Reader"
                          className="font-mono-code cursor-pointer text-[0.74rem] text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                        >
                          {p.source_id} · Sec {p.section_num} ({p.origin})
                        </button>
                        <p className="mt-1 text-[var(--ink)]">{p.text}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === "amendments" && activeId && (
            <AmendmentsPanel
              key={activeId}
              agreementId={activeId}
              isUpload={detail?.source === "upload"}
              onChanged={() => {
                changeAsOf("");
                setReport(null);
                setQuestion(AMENDMENT_QUESTION);
              }}
              onExample={openAmendmentExample}
              onUpload={() => setUploadOpen(true)}
              onJump={jumpToClause}
            />
          )}

          {/* Tab 2: 17-Point Clause Report */}
          {tab === "report" && (
            <div className="mt-6 space-y-5">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <p className="type-small max-w-[54ch] text-[var(--ink-muted)]">
                  Checks the 17 standard NDA points from the ContractNLI benchmark. Points that were in the benchmark have saved answers and load free. The rest need a live AI answer.
                </p>
                <div className="flex flex-wrap gap-3">
                  <button
                    type="button"
                    disabled={reportLoading || !activeId}
                    onClick={() => handleRunReport(false)}
                    className="btn-primary"
                  >
                    {reportLoading ? "Running..." : "Load saved report ($0)"}
                  </button>
                  <button
                    type="button"
                    disabled={reportLoading || !activeId}
                    onClick={() => handleRunReport(true)}
                    className="cursor-pointer rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] px-4 py-2 font-heading text-[0.9rem] font-medium text-[var(--ink)] hover:border-[var(--cobalt)]"
                  >
                    {liveProgress ? liveProgress : "Score missing live"}
                  </button>
                  {liveProgress && (
                    <button
                      type="button"
                      onClick={() => {
                        reportStopRef.current = true;
                      }}
                      className="cursor-pointer rounded-[10px] border border-[var(--rule)] bg-[var(--bg-paper-soft)] px-3 py-2 font-heading text-[0.85rem] text-[var(--ink)]"
                    >
                      Stop
                    </button>
                  )}
                </div>
              </div>

              {reportError && (
                <p className="rounded-[9px] border border-[var(--rule)] bg-[var(--bg-paper-soft)] p-3 text-[0.88rem]">
                  {reportError}
                </p>
              )}

              {report && (
                <>
                  <div className="flex flex-wrap gap-x-6 gap-y-2 border-y border-[var(--rule)] py-3 font-mono-code text-[0.8rem] text-[var(--ink-muted)]">
                    <span>Hypotheses: {report.hypotheses_count}</span>
                    <span>Saved answers: {report.cached_hits} of {report.hypotheses_count}</span>
                    <span>Live cost: ${report.live_cost_usd.toFixed(6)}</span>
                    <span>HydraDB graph: {report.graph_active ? "active" : "fallback"}</span>
                  </div>

                  <div className="overflow-x-auto rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)]">
                    <table className="w-full border-collapse text-left text-[0.88rem] tabular-nums">
                      <thead>
                        <tr className="border-b border-[var(--rule)] bg-[var(--bg-paper-soft)] font-heading text-[0.78rem] font-medium text-[var(--ink-muted)]">
                          <th className="px-4 py-3">Hypothesis</th>
                          <th className="px-4 py-3">Verdict</th>
                          <th className="px-4 py-3 text-right">Ret+Graph</th>
                          <th className="px-4 py-3 text-right">Paths</th>
                          <th className="px-4 py-3 text-right">Trace</th>
                        </tr>
                      </thead>
                      <tbody>
                        {report.items.map((row) => {
                          const open = Boolean(openDrawers[row.hypothesis_id]);
                          const lat = (row.retrieval_ms + row.graph_ms).toFixed(1);
                          return (
                            <Fragment key={row.hypothesis_id}>
                              <tr className="border-b border-[var(--rule)]">
                                <td className="px-4 py-3">
                                  <p className="font-heading font-medium text-[var(--ink)]">
                                    {row.short_desc}
                                  </p>
                                  <p className="text-[0.82rem] text-[var(--ink-muted)]">
                                    {row.hypothesis}
                                  </p>
                                </td>
                                <td className="px-4 py-3 font-mono-code text-[0.8rem] text-[var(--cobalt)]">
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span>{row.answer === "Uncached" ? "Not scored yet" : row.answer}</span>
                                    {row.answer === "Uncached" && (
                                      <button
                                        type="button"
                                        disabled={scoringHypId !== null}
                                        onClick={() => handleScoreOne(row.hypothesis_id)}
                                        className="cursor-pointer rounded-[7px] border border-[var(--rule)] bg-[var(--bg-paper)] px-2 py-0.5 font-heading text-[0.74rem] text-[var(--ink)] hover:border-[var(--cobalt)]"
                                      >
                                        {scoringHypId === row.hypothesis_id ? "..." : "Score live"}
                                      </button>
                                    )}
                                  </div>
                                </td>
                                <td className="px-4 py-3 text-right font-mono-code text-[0.8rem] text-[var(--ink-muted)]">
                                  {lat} ms
                                </td>
                                <td className="px-4 py-3 text-right font-mono-code text-[0.8rem]">
                                  {row.graph_paths.length}
                                </td>
                                <td className="px-4 py-3 text-right">
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setOpenDrawers((prev) => ({
                                        ...prev,
                                        [row.hypothesis_id]: !prev[row.hypothesis_id],
                                      }))
                                    }
                                    className="inline-flex cursor-pointer items-center gap-1 font-heading text-[0.82rem] text-[var(--cobalt)]"
                                  >
                                    <span>{open ? "Hide" : "Inspect"}</span>
                                    {open ? (
                                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                                    ) : (
                                      <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                                    )}
                                  </button>
                                </td>
                              </tr>
                              {open && (
                                <tr
                                  key={`${row.hypothesis_id}-drawer`}
                                  className="border-b border-[var(--rule)] bg-[var(--bg-paper)]"
                                >
                                  <td colSpan={5} className="space-y-3 px-4 py-4">
                                    <p className="text-[0.86rem] text-[var(--ink)]">
                                      <strong className="font-heading font-medium">
                                        Rationale:
                                      </strong>{" "}
                                      {row.rationale}
                                    </p>
                                    {row.graph_paths.length > 0 && (
                                      <div className="space-y-1">
                                        {row.graph_paths.map((gp) => (
                                          <div
                                            key={gp}
                                            className="rounded-[7px] bg-[var(--cobalt-tint)] px-2.5 py-1.5 font-mono-code text-[0.75rem] text-[var(--cobalt)]"
                                          >
                                            {gp}
                                          </div>
                                        ))}
                                      </div>
                                    )}
                                    <div className="space-y-2">
                                      {row.passages.map((p) => (
                                        <div
                                          key={p.source_id}
                                          className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-surface)] p-3 text-[0.82rem]"
                                        >
                                          <button
                                            type="button"
                                            onClick={() => jumpToClause(p.source_id)}
                                            title="Open in Document Reader"
                                            className="font-mono-code cursor-pointer text-[0.74rem] text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                                          >
                                            {p.source_id} · Sec {p.section_num} ({p.origin})
                                          </button>
                                          <p className="mt-1 text-[var(--ink)]">{p.text}</p>
                                        </div>
                                      ))}
                                    </div>
                                  </td>
                                </tr>
                              )}
                            </Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </div>
          )}

          {/* Tab 3: Definition Explorer */}
          {tab === "definitions" && (
            <div className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-12">
              <div className="space-y-3 lg:col-span-5">
                <input
                  type="search"
                  value={defFilter}
                  onChange={(e) => setDefFilter(e.target.value)}
                  placeholder="Filter defined terms..."
                  className="w-full rounded-[9px] border border-[var(--rule)] bg-[var(--bg-surface)] px-3 py-2 text-[0.88rem]"
                />
                <div className="max-h-[420px] space-y-1.5 overflow-y-auto">
                  {filteredDefs.map((term) => {
                    const active = activeDef?.term_id === term.term_id;
                    return (
                      <button
                        key={term.term_id}
                        type="button"
                        onClick={() => setSelectedTermId(term.term_id)}
                        className={`w-full cursor-pointer rounded-[9px] border px-3 py-2.5 text-left text-[0.86rem] transition-colors ${
                          active
                            ? "border-[var(--cobalt)] bg-[var(--cobalt-tint)]/55"
                            : "border-[var(--rule)] bg-[var(--bg-surface)] hover:border-[var(--ink-muted)]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-heading font-medium text-[var(--ink)]">
                            {term.name}
                          </span>
                          <span className="font-mono-code text-[0.74rem] text-[var(--ink-muted)]">
                            {term.usage_count} uses
                          </span>
                        </div>
                      </button>
                    );
                  })}
                  {!filteredDefs.length && (
                    <p className="type-small text-[var(--ink-muted)]">No defined terms match.</p>
                  )}
                </div>
              </div>

              <div className="rounded-[10px] border border-[var(--rule)] bg-[var(--bg-surface)] p-5 lg:col-span-7">
                {activeDef ? (
                  <div className="space-y-4">
                    <div>
                      <h3 className="type-item-heading text-[var(--ink)]">{activeDef.name}</h3>
                      <button
                        type="button"
                        onClick={() => jumpToClause(activeDef.definition_clause_id)}
                        title="Open in Document Reader"
                        className="font-mono-code mt-1 cursor-pointer text-left text-[0.76rem] text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                      >
                        {activeDef.definition_kind} · {activeDef.definition_clause_id} (Section{" "}
                        {activeDef.definition_section || "-"})
                      </button>
                    </div>
                    <div className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] p-3.5 text-[0.88rem] leading-[1.58] text-[var(--ink)]">
                      {activeDef.definition_text}
                    </div>
                    <div>
                      <h4 className="font-heading text-[0.9rem] font-medium text-[var(--ink)]">
                        Referenced in {activeDef.usage_count} clause(s)
                      </h4>
                      <div className="mt-2.5 space-y-2">
                        {activeDef.usages.map((u) => (
                          <div
                            key={u.source_id}
                            className="rounded-[8px] border border-[var(--rule)] bg-[var(--bg-paper)] p-3 text-[0.82rem]"
                          >
                            <button
                              type="button"
                              onClick={() => jumpToClause(u.source_id)}
                              title="Open in Document Reader"
                              className="font-mono-code cursor-pointer text-[0.74rem] text-[var(--cobalt)] underline decoration-[var(--rule)] underline-offset-4 hover:decoration-[var(--cobalt)]"
                            >
                              {u.source_id} · Section {u.section_num}
                            </button>
                            <p className="mt-1 text-[var(--ink-muted)]">{u.text}</p>
                          </div>
                        ))}
                        {activeDef.usages.length === 0 && (
                          <p className="type-small text-[var(--ink-muted)]">
                            No secondary clause usages extracted.
                          </p>
                        )}
                      </div>
                    </div>
                  </div>
                ) : (
                  <p className="type-small text-[var(--ink-muted)]">
                    Select a defined term to inspect its definition and usages.
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Tab 4: Document Reader */}
          {tab === "reader" && (
            <div className="mt-6 space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--rule)] pb-3">
                <p className="type-small text-[var(--ink-muted)]">
                  Full parsed structure. Click any cited clause ID in Compare, Report, or
                  Definitions to jump here.
                </p>
                {highlightedClauseId && (
                  <span className="font-mono-code text-[0.78rem] text-[var(--cobalt)]">
                    Highlighted: {highlightedClauseId}
                  </span>
                )}
              </div>

              {(detail?.sections || []).map((sec) => (
                <div key={sec.section_id} className="space-y-3">
                  <h3 className="font-heading text-[1rem] font-medium text-[var(--ink)]">
                    Section {sec.section_num}
                    {sec.title ? ` — ${sec.title}` : ""}
                  </h3>
                  <div className="space-y-2.5">
                    {sec.clauses.map((c) => {
                      const active = highlightedClauseId === c.source_id;
                      return (
                        <div
                          key={c.source_id}
                          id={`clause-${c.source_id}`}
                          className={`rounded-[9px] border p-4 text-[0.9rem] leading-[1.6] transition-colors ${
                            active
                              ? "border-[var(--cobalt)] bg-[var(--cobalt-tint)]/55"
                              : "border-[var(--rule)] bg-[var(--bg-surface)]"
                          }`}
                        >
                          <div className="font-mono-code mb-1.5 text-[0.74rem] text-[var(--cobalt)]">
                            {c.source_id}
                          </div>
                          <p className="whitespace-pre-wrap text-[var(--ink)]">{c.text}</p>
                        </div>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
