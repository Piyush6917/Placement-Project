import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import {
  Activity,
  AlertCircle,
  ArrowDownToLine,
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  BookOpen,
  BriefcaseBusiness,
  Building2,
  CheckCircle2,
  ChevronDown,
  Clock3,
  Database,
  ExternalLink,
  FileClock,
  FileSearch,
  FileText,
  Globe2,
  History,
  LayoutDashboard,
  Link2,
  Loader2,
  MapPin,
  Menu,
  Newspaper,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users,
  X,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import "./App.css";

const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

type JsonRecord = Record<string, unknown>;
type PageKey = "dashboard" | "research" | "reports" | "evidence" | "sources" | "history" | "settings";
type JobStatus = "queued" | "running" | "completed" | "failed" | string;

interface ResearchResult extends JsonRecord {
  report?: unknown;
}

interface ResearchJob {
  job_id: string;
  status: JobStatus;
  stage?: string;
  message?: string;
  run_id?: string | null;
  result?: ResearchResult | null;
  error?: string | null;
}

interface ReportSummary {
  run_id: string;
  company_name: string;
  website?: string | null;
  country?: string | null;
  status: string;
  is_partial: boolean;
  claims_count: number;
  sources_count: number;
  created_at?: string | null;
  completed_at?: string | null;
}

interface HistoryItem {
  jobId: string;
  company: string;
  website: string;
  country: string;
  status: JobStatus;
  stage: string;
  message: string;
  runId: string | null;
  updatedAt: string;
}

interface SectionConfig {
  key: string;
  title: string;
  icon: LucideIcon;
}

const sections: SectionConfig[] = [
  { key: "overview", title: "Company Overview", icon: BriefcaseBusiness },
  { key: "products_services", title: "Products & Services", icon: Sparkles },
  { key: "business_model_customers", title: "Business Model & Customers", icon: Users },
  { key: "founders_leadership", title: "Founders & Leadership", icon: BadgeCheck },
  { key: "funding_financials", title: "Funding & Financials", icon: Activity },
  { key: "recent_news", title: "Recent News", icon: Newspaper },
  { key: "competitors", title: "Competitors", icon: FileSearch },
  { key: "risks_red_flags", title: "Risks & Red Flags", icon: ShieldAlert },
];

const navItems: { key: PageKey; label: string; icon: LucideIcon }[] = [
  { key: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { key: "research", label: "Research", icon: Search },
  { key: "reports", label: "Reports", icon: FileText },
  { key: "evidence", label: "Evidence explorer", icon: FileSearch },
  { key: "sources", label: "Sources", icon: Link2 },
  { key: "history", label: "Research history", icon: History },
  { key: "settings", label: "Settings", icon: Settings },
];

const pageTitles: Record<PageKey, string> = {
  dashboard: "Company intelligence",
  research: "Research workspace",
  reports: "Research report",
  evidence: "Evidence explorer",
  sources: "Source library",
  history: "Research history",
  settings: "Workspace settings",
};

function record(value: unknown): JsonRecord | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as JsonRecord
    : null;
}

function list(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function safeExternalUrl(value: unknown): string | null {
  const raw = stringValue(value);
  if (!raw) return null;

  try {
    const url = new URL(raw);
    return url.protocol === "https:" || url.protocol === "http:" ? url.toString() : null;
  } catch {
    return null;
  }
}

function textFrom(value: unknown, fallback = "") {
  return stringValue(value) ?? fallback;
}

function formatCount(value: number | null | undefined) {
  return value === null || value === undefined ? "—" : new Intl.NumberFormat().format(value);
}

function formatConfidence(value: unknown): string | null {
  const confidence = numberValue(value);
  if (confidence === null || confidence < 0) return null;
  const percentage = confidence <= 1 ? confidence * 100 : confidence;
  return `${Math.round(percentage)}% confidence`;
}

function toResearchJob(value: unknown): ResearchJob | null {
  const data = record(value);
  if (!data || typeof data.job_id !== "string" || typeof data.status !== "string") return null;
  const result = record(data.result);
  return {
    job_id: data.job_id,
    status: data.status,
    stage: stringValue(data.stage) ?? undefined,
    message: stringValue(data.message) ?? undefined,
    run_id: stringValue(data.run_id),
    result: result as ResearchResult | null,
    error: stringValue(data.error),
  };
}

function getClaims(section: unknown): JsonRecord[] {
  const sectionData = record(section);
  return list(sectionData?.claims).map(record).filter((claim): claim is JsonRecord => claim !== null);
}

function getCitations(claim: JsonRecord): JsonRecord[] {
  return list(claim.citations).map(record).filter((citation): citation is JsonRecord => citation !== null);
}

function getConflictClaims(conflict: JsonRecord): JsonRecord[] {
  return list(conflict.claims).map(record).filter((claim): claim is JsonRecord => claim !== null);
}

function sourceDomain(source: JsonRecord): string {
  const url = safeExternalUrl(source.url);
  if (!url) return "Unknown domain";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Unknown domain";
  }
}

function downloadJson(value: unknown, filename: string) {
  const blob = new Blob([JSON.stringify(value, null, 2)], { type: "application/json" });
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(objectUrl);
}

function App() {
  const [page, setPage] = useState<PageKey>("dashboard");
  const [company, setCompany] = useState("");
  const [website, setWebsite] = useState("");
  const [country, setCountry] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<ResearchJob | null>(null);
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [historyItems, setHistoryItems] = useState<HistoryItem[]>([]);
  const [savedReports, setSavedReports] = useState<ReportSummary[]>([]);
  const [reportsLoading, setReportsLoading] = useState(false);
  const [reportsError, setReportsError] = useState("");
  const [openingReportId, setOpeningReportId] = useState<string | null>(null);

  const [backendOnline, setBackendOnline] = useState(false);
  const [backendChecking, setBackendChecking] = useState(true);

  async function refreshSavedReports() {
    try {
      const response = await fetch(`${API_URL}/api/v1/research/reports`);
      const body: unknown = await response.json().catch(() => null);
      const data = record(body);
      if (!response.ok) {
        throw new Error(textFrom(data?.detail, `Unable to load saved reports (${response.status}).`));
      }
      const items = list(data?.reports)
        .map(record)
        .filter((item): item is JsonRecord => item !== null)
        .filter((item) => typeof item.run_id === "string")
        .map((item) => ({
          run_id: String(item.run_id),
          company_name: textFrom(item.company_name, "Unknown company"),
          website: stringValue(item.website),
          country: stringValue(item.country),
          status: textFrom(item.status, "unknown"),
          is_partial: item.is_partial === true,
          claims_count: numberValue(item.claims_count) ?? 0,
          sources_count: numberValue(item.sources_count) ?? 0,
          created_at: stringValue(item.created_at),
          completed_at: stringValue(item.completed_at),
        }));
      setSavedReports(items);
      setReportsError("");
    } catch (err) {
      setReportsError(err instanceof Error ? err.message : "Unable to load saved reports.");
    }
  }

  async function openSavedReport(runId: string) {
    setOpeningReportId(runId);
    setReportsError("");
    try {
      const response = await fetch(`${API_URL}/api/v1/research/reports/${encodeURIComponent(runId)}`);
      const body: unknown = await response.json().catch(() => null);
      const data = record(body);
      if (!response.ok) {
        throw new Error(textFrom(data?.detail, `Unable to open report (${response.status}).`));
      }
      const envelope = record(data?.report);
      if (!envelope || !record(envelope.json)) {
        throw new Error("The server returned an invalid saved report.");
      }
      setResult({
        status: textFrom(data?.status, "completed"),
        run_id: runId,
        report: envelope,
      });
      setPage("reports");
      setSearchQuery("");
    } catch (err) {
      setReportsError(err instanceof Error ? err.message : "Unable to open saved report.");
    } finally {
      setOpeningReportId(null);
    }
  }

  // Load the database-backed report library whenever the app starts.
  useEffect(() => {
    void refreshSavedReports();
  }, []);

  // The health check schedules the next request only after the previous one completes.
  useEffect(() => {
    let active = true;
    let timeoutId: number | undefined;
    let controller: AbortController | null = null;

    async function checkBackend() {
      controller = new AbortController();
      try {
        const response = await fetch(`${API_URL}/health`, { signal: controller.signal });
        if (active) setBackendOnline(response.ok);
      } catch (err) {
        if (active && !(err instanceof Error && err.name === "AbortError")) setBackendOnline(false);
      } finally {
        if (active) {
          setBackendChecking(false);
          timeoutId = window.setTimeout(checkBackend, 10000);
        }
      }
    }

    void checkBackend();
    return () => {
      active = false;
      if (timeoutId !== undefined) window.clearTimeout(timeoutId);
      controller?.abort();
    };
  }, []);

  // Poll sequentially, so a slow request can never overlap its next poll.
  useEffect(() => {
    if (!jobId) return;

    let active = true;
    let timeoutId: number | undefined;
    let controller: AbortController | null = null;

    async function pollJob() {
      controller = new AbortController();
      try {
        const response = await fetch(`${API_URL}/api/v1/research/jobs/${jobId}`, {
          signal: controller.signal,
        });
        const body: unknown = await response.json().catch(() => null);
        const data = record(body);
        if (!response.ok) {
          throw new Error(textFrom(data?.detail, `Unable to retrieve job status (${response.status}).`));
        }

        const nextJob = toResearchJob(body);
        if (!nextJob) throw new Error("The server returned an invalid research job status.");
        if (!active) return;

        setJob(nextJob);
        setHistoryItems((current) => current.map((item) => item.jobId === jobId
          ? {
            ...item,
            status: nextJob.status,
            stage: nextJob.stage ?? nextJob.status,
            message: nextJob.message ?? item.message,
            runId: nextJob.run_id ?? item.runId,
            updatedAt: new Date().toISOString(),
          }
          : item));

        if (nextJob.status === "completed") {
          setResult(nextJob.result ?? null);
          setLoading(false);
          void refreshSavedReports();
          return;
        }
        if (nextJob.status === "failed") {
          setError(nextJob.error || nextJob.message || "The research job failed.");
          setLoading(false);
          return;
        }

        timeoutId = window.setTimeout(pollJob, 1800);
      } catch (err) {
        if (!active || (err instanceof Error && err.name === "AbortError")) return;
        const message = err instanceof Error ? err.message : "Unable to retrieve research progress.";
        setError(message);
        setLoading(false);
        setHistoryItems((current) => current.map((item) => item.jobId === jobId
          ? { ...item, status: "failed", message, updatedAt: new Date().toISOString() }
          : item));
      }
    }

    void pollJob();
    return () => {
      active = false;
      if (timeoutId !== undefined) window.clearTimeout(timeoutId);
      controller?.abort();
    };
  }, [jobId]);

  async function startResearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (loading) return;
    if (!company.trim()) {
      setError("Enter a company name to begin.");
      return;
    }
    if (!backendOnline) {
      setError("Backend is offline. Start the FastAPI server first.");
      return;
    }

    setLoading(true);
    setError("");
    // Keep the currently open report visible until the new run completes.
    setJob(null);
    setJobId(null);

    try {
      const response = await fetch(`${API_URL}/api/v1/research/orchestrate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          company_name: company.trim(),
          website: website.trim() || null,
          country: country.trim() || null,
        }),
      });
      const body: unknown = await response.json().catch(() => null);
      const data = record(body);
      if (!response.ok) {
        throw new Error(textFrom(data?.detail, "Research request failed."));
      }
      const acceptedJobId = stringValue(data?.job_id);
      if (!acceptedJobId) throw new Error("The server accepted the request but did not return a job ID.");

      const acceptedJob: ResearchJob = {
        job_id: acceptedJobId,
        status: textFrom(data?.status, "queued"),
        stage: textFrom(data?.status, "queued"),
        message: textFrom(data?.message, "Research job accepted."),
      };
      setJobId(acceptedJobId);
      setJob(acceptedJob);
      setHistoryItems((current) => [{
        jobId: acceptedJobId,
        company: company.trim(),
        website: website.trim(),
        country: country.trim(),
        status: acceptedJob.status,
        stage: acceptedJob.stage ?? acceptedJob.status,
        message: acceptedJob.message ?? "Research job accepted.",
        runId: null,
        updatedAt: new Date().toISOString(),
      }, ...current]);
      setPage("research");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to connect to the research server.");
      setLoading(false);
    }
  }

  const reportEnvelope = record(result?.report);
  const reportJson = record(reportEnvelope?.json);
  const report = reportJson ?? reportEnvelope;
  const companyData = record(report?.company);
  const runData = record(report?.research_run);
  const summary = record(report?.summary);
  const sectionsData = record(report?.sections);
  const sourceList = list(report?.sources).map(record).filter((source): source is JsonRecord => source !== null);
  const conflictList = list(report?.conflicts).map(record).filter((conflict): conflict is JsonRecord => conflict !== null);
  const sectionEntries = sections.map((config) => {
    const data = record(sectionsData?.[config.key]);
    return { ...config, data, claims: getClaims(data) };
  });
  const allClaims: (JsonRecord & { sectionTitle: string })[] = sectionEntries.flatMap((section) => section.claims.map((claim) => ({
    ...claim,
    sectionTitle: section.title,
  })));
  const conflictClaimIds = new Set(conflictList.flatMap((conflict) => getConflictClaims(conflict)
    .map((conflictClaim) => conflictClaim.id)
    .filter((id): id is string | number => typeof id === "string" || typeof id === "number")
    .map(String)));

  const sourcesCollected = numberValue(summary?.total_sources) ?? sourceList.length;
  const verifiedClaims = numberValue(summary?.included_claims) ?? allClaims.length;
  const conflictsDetected = numberValue(summary?.total_conflicts) ?? conflictList.length;
  const sectionsCovered = sectionEntries.filter((section) => section.claims.length > 0).length;
  const companyName = stringValue(companyData?.name) ?? (company.trim() || "Research workspace");
  const companyWebsite = stringValue(companyData?.website) ?? website.trim();
  const companyCountry = stringValue(companyData?.country) ?? country.trim();
  const identity = record(result?.identity);
  const isPartial = runData?.is_partial === true;
  const normalizedSearch = searchQuery.trim().toLowerCase();

  const filteredSources = sourceList.filter((source) => {
    const text = [source.title, source.url, source.retrieval_status, sourceDomain(source)]
      .map((value) => stringValue(value) ?? "").join(" ").toLowerCase();
    return text.includes(normalizedSearch);
  });
  const filteredClaims = allClaims.filter((claim) => {
    const citationText = getCitations(claim).map((citation) => [citation.title, citation.url, citation.evidence]
      .map((value) => stringValue(value) ?? "").join(" ")).join(" ");
    return `${stringValue(claim.statement) ?? ""} ${claim.sectionTitle} ${citationText}`
      .toLowerCase().includes(normalizedSearch);
  });
  const filteredHistory = historyItems.filter((item) =>
    `${item.company} ${item.website} ${item.country} ${item.status} ${item.message}`.toLowerCase().includes(normalizedSearch));

  const countsByDomain = new Map<string, number>();
  for (const source of sourceList) {
    const domain = sourceDomain(source);
    countsByDomain.set(domain, (countsByDomain.get(domain) ?? 0) + 1);
  }
  const domainCounts = [...countsByDomain.entries()].sort((a, b) => b[1] - a[1]).slice(0, 6);
  const maxDomainCount = Math.max(0, ...domainCounts.map(([, count]) => count));
  const maxSectionClaims = Math.max(0, ...sectionEntries.map((section) => section.claims.length));

  function navigate(nextPage: PageKey) {
    setPage(nextPage);
    setMobileNavOpen(false);
  }

  function handleExport() {
    if (!report) return;
    downloadJson(reportJson ?? report, `${companyName.toLowerCase().replace(/[^a-z0-9]+/g, "-")}-intelligence-report.json`);
  }

  function handleExportPdf() {
    if (!report) return;
    // The browser's print dialog can save the report as a PDF without a new dependency.
    window.print();
  }

  function sectionRenderer(section: typeof sectionEntries[number], index: number) {
    const Icon = section.icon;
    const isAvailable = section.claims.length > 0;
    const sectionStatus = stringValue(section.data?.status);
    const supportedCount = section.claims.filter((claim) =>
      ["supported", "verified"].includes(textFrom(claim.verification_status, "").toLowerCase())
    ).length;
    return (
      <section className={`report-section-editorial ${isAvailable ? "is-available" : "is-missing"}`} id={`report-${section.key}`} key={section.key}>
        <div className="report-section-heading">
          <div className="report-section-title">
            <span className="section-icon"><Icon size={18} /></span>
            <div>
              <span className="section-kicker">SECTION {String(index + 1).padStart(2, "0")}</span>
              <h3>{section.title}</h3>
              <p>{isAvailable ? `${section.claims.length} findings · ${supportedCount} supported` : "No citation-backed findings returned"}</p>
            </div>
          </div>
          <span className={`status-pill ${isAvailable ? "status-supported" : "status-missing"}`}>
            {isAvailable ? <><ShieldCheck size={13} /> Available</> : <><AlertCircle size={13} /> {sectionStatus === "information_not_found" ? "Not found" : "Missing"}</>}
          </span>
        </div>
        <div className="editorial-findings">
          {isAvailable ? section.claims.map((claim, claimIndex) => {
            const claimId = claim.claim_id;
            const isConflicted = (typeof claimId === "string" || typeof claimId === "number") && conflictClaimIds.has(String(claimId));
            const citations = getCitations(claim);
            const status = textFrom(claim.verification_status, "unverified").toLowerCase().replaceAll("_", " ");
            const statusClass = status === "supported" || status === "verified" ? "supported" :
              status === "contradicted" ? "contradicted" :
              status === "unverified" ? "unverified" : "review";
            return (
              <article className="editorial-finding" key={`${String(claimId ?? section.key)}-${claimIndex}`}>
                <div className="editorial-finding-main">
                  <div className="editorial-finding-meta">
                    <span className={`finding-status-tag ${statusClass}`}>
                      {statusClass === "supported" ? <CheckCircle2 size={13} /> : <AlertCircle size={13} />}
                      {status}
                    </span>
                    {formatConfidence(claim.confidence) && <span className="confidence">{formatConfidence(claim.confidence)}</span>}
                    {isConflicted && <span className="conflict-tag"><ShieldAlert size={12} /> Conflict</span>}
                  </div>
                  <p className="editorial-finding-statement">{textFrom(claim.statement, "Finding text was not included in this report.")}</p>
                  <details className="evidence-disclosure">
                    <summary>
                      <span><Link2 size={13} /> {citations.length} {citations.length === 1 ? "source" : "sources"}</span>
                      <span>View evidence <ChevronDown size={13} /></span>
                    </summary>
                    {citations.length > 0 ? (
                      <div className="editorial-citations">
                        {citations.map((citation, citationIndex) => {
                          const href = safeExternalUrl(citation.url);
                          return (
                            <div className="editorial-citation" key={`${String(citation.source_id ?? citationIndex)}-${citationIndex}`}>
                              <div className="citation-index">{String(citationIndex + 1).padStart(2, "0")}</div>
                              <div className="citation-content">
                                <p>{textFrom(citation.evidence, "Supporting evidence text was not included.")}</p>
                                {href ? <a href={href} target="_blank" rel="noopener noreferrer">
                                  {textFrom(citation.title, new URL(href).hostname)} <ExternalLink size={12} />
                                </a> : <span className="unavailable-link">Source URL unavailable</span>}
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    ) : <div className="missing-note">No source citations were included for this finding.</div>}
                  </details>
                </div>
                <span className="finding-number">{String(claimIndex + 1).padStart(2, "0")}</span>
              </article>
            );
          }) : (
            <div className="missing-section-note">
              <AlertCircle size={16} />
              <div>
                <strong>Information not found</strong>
                <p>{textFrom(record(report?.missing_information && list(report.missing_information).find((item) => record(item)?.section === section.key))?.reason, "No citation-backed findings were included for this research section.")}</p>
              </div>
            </div>
          )}
        </div>
      </section>
    );
  }

  function researchForm() {
    return (
      <section className="panel research-form-panel">
        <div className="panel-heading">
          <div className="panel-icon purple"><Search size={18} /></div>
          <div><h2>Start an investigation</h2><p>Build a source-backed profile with verified claims and clear citations.</p></div>
        </div>
        <form onSubmit={startResearch}>
          <div className="field">
            <label htmlFor="company-name">Company name <span>*</span></label>
            <input id="company-name" value={company} onChange={(event) => setCompany(event.target.value)} placeholder="Enter a company name" disabled={loading} required />
          </div>
          <div className="field-grid">
            <div className="field">
              <label htmlFor="company-website">Official website</label>
              <div className="input-icon-wrap"><Globe2 size={16} /><input id="company-website" type="url" value={website} onChange={(event) => setWebsite(event.target.value)} placeholder="https://company.com" disabled={loading} /></div>
            </div>
            <div className="field">
              <label htmlFor="company-country">Country</label>
              <div className="input-icon-wrap"><MapPin size={16} /><input id="company-country" value={country} onChange={(event) => setCountry(event.target.value)} placeholder="Optional" disabled={loading} /></div>
            </div>
          </div>
          <div className="form-bottomline">
            <p><ShieldCheck size={15} /> Official website helps confirm company identity.</p>
            <button className="primary-button" type="submit" disabled={loading || !backendOnline}>
              {loading ? <><Loader2 className="spin" size={16} /> Researching</> : <>Start research <ArrowUpRight size={16} /></>}
            </button>
          </div>
        </form>
      </section>
    );
  }

  function identityOutcomeCard() {
    if (!result || report) return null;
    const identityResult = record(result.identity);
    if (!identityResult && !stringValue(result.message)) return null;

    const status = stringValue(identityResult?.status) ?? "unavailable";
    const reason = stringValue(identityResult?.reason) ?? stringValue(result.message) ?? "No report was returned for this research request.";
    const candidates = list(identityResult?.candidates)
      .map(record)
      .filter((candidate): candidate is JsonRecord => candidate !== null);

    return (
      <section className="identity-outcome panel">
        <div className="identity-outcome-heading">
          <div className={`identity-outcome-icon ${status === "confirmed" ? "verified" : "unverified"}`}>
            {status === "confirmed" ? <ShieldCheck size={17} /> : <AlertCircle size={17} />}
          </div>
          <div className="identity-outcome-copy">
            <div className="eyebrow">IDENTITY RESOLUTION</div>
            <h3>Identity {status.replaceAll("_", " ")}</h3>
            <p>{reason}</p>
          </div>
          <span className={`identity-badge ${status === "confirmed" ? "verified" : "unverified"}`}>{status.replaceAll("_", " ")}</span>
        </div>
        {candidates.length > 0 && <div className="identity-candidates">
          <div className="micro-label">POSSIBLE MATCHES · NOT VERIFIED</div>
          {candidates.map((candidate, index) => {
            const candidateWebsite = safeExternalUrl(candidate.website);
            return <article className="identity-candidate" key={`${textFrom(candidate.domain, textFrom(candidate.name, "candidate"))}-${index}`}>
              <div><strong>{textFrom(candidate.name, "Unnamed candidate")}</strong><span>{[stringValue(candidate.domain), stringValue(candidate.country)].filter(Boolean).join(" · ") || "Company details not provided"}</span></div>
              {candidateWebsite && <a href={candidateWebsite} target="_blank" rel="noopener noreferrer">Visit website <ExternalLink size={12} /></a>}
              {stringValue(candidate.description) && <p>{stringValue(candidate.description)}</p>}
              {list(candidate.source_urls).map((source, sourceIndex) => {
                const href = safeExternalUrl(source);
                return href ? <a className="candidate-source-link" key={`${href}-${sourceIndex}`} href={href} target="_blank" rel="noopener noreferrer">Identity source {sourceIndex + 1} <ExternalLink size={11} /></a> : null;
              })}
            </article>;
          })}
        </div>}
      </section>
    );
  }

  function progressPanel() {
    if (!job && !error) return null;
    if (job?.status === "completed") return (
      <section className="job-panel job-complete">
        <div className="job-icon"><CheckCircle2 size={18} /></div>
        <div className="job-copy"><div className="job-title-row"><strong>Research completed</strong><span className="status-pill status-supported">Completed</span></div><p>{job.message ?? "Research orchestration finished."}</p>{job.run_id && <small>Run ID · {job.run_id}</small>}</div>
      </section>
    );
    if (job?.status === "failed" || error) return (
      <section className="job-panel job-failed">
        <div className="job-icon"><AlertCircle size={18} /></div>
        <div className="job-copy"><div className="job-title-row"><strong>Research needs attention</strong><span className="status-pill status-failed">Failed</span></div><p>{error || job?.error || job?.message || "The research job failed."}</p></div>
      </section>
    );
    return (
      <section className="job-panel job-running">
        <div className="job-icon"><Loader2 className="spin" size={18} /></div>
        <div className="job-copy"><div className="job-title-row"><strong>{job?.status === "queued" ? "Investigation queued" : "Investigation in progress"}<span className="progress-pulse" /></strong><span className="status-pill status-running">{textFrom(job?.status, "Waiting")}</span></div><p>{job?.message ?? "Resolving company identity and gathering source evidence."}</p><div className="job-meta"><span>Stage · {textFrom(job?.stage, "Preparing")}</span>{jobId && <span>Job · {jobId.slice(0, 8)}</span>}</div></div>
      </section>
    );
  }

  function metricCard(label: string, value: number, detail: string, Icon: LucideIcon, tone: string) {
    return <article className="metric-card" key={label}><div className={`metric-icon ${tone}`}><Icon size={17} /></div><div className="metric-label">{label}</div><div className="metric-value">{formatCount(value)}</div><div className="metric-detail">{detail}</div></article>;
  }

  function companyOverview() {
    const overview = sectionEntries.find((section) => section.key === "overview");
    const overviewClaims = overview?.claims ?? [];
    const websiteHref = safeExternalUrl(companyWebsite);
    const identityStatus = stringValue(identity?.status) ?? "not provided";
    return (
      <section className="company-overview panel">
        <div className="company-overview-main">
          <div className="company-avatar"><Building2 size={23} /></div>
          <div className="company-identity">
            <div className="eyebrow">COMPANY PROFILE</div>
            <h2>{companyName}</h2>
            <div className="identity-line">
              <span className={`identity-badge ${identityStatus === "confirmed" ? "verified" : "unverified"}`}>
                {identityStatus === "confirmed" ? <ShieldCheck size={14} /> : <AlertCircle size={14} />}
                Identity {identityStatus}
              </span>
              {companyWebsite && (websiteHref ? <a href={websiteHref} target="_blank" rel="noopener noreferrer" className="company-link">{new URL(websiteHref).hostname.replace(/^www\./, "")} <ExternalLink size={12} /></a> : <span className="company-meta"><Globe2 size={13} /> {companyWebsite}</span>)}
              {companyCountry && <span className="company-meta"><MapPin size={13} /> {companyCountry}</span>}
            </div>
            {stringValue(identity?.reason) && <p className="identity-reason">{stringValue(identity?.reason)}</p>}
          </div>
          <button className="secondary-button profile-action" onClick={() => navigate("reports")}><FileText size={15} /> View report <ArrowRight size={14} /></button>
        </div>
        <div className="company-overview-bottom">
          <div className="overview-summary"><span className="micro-label">RESEARCH SUMMARY</span><p>{overviewClaims.length ? textFrom(overviewClaims[0].statement, "") : "No company overview findings were returned in this report."}</p></div>
          <div className="company-meta-grid">
            <div><span className="micro-label">COUNTRY</span><strong>{companyCountry || "Not provided"}</strong></div>
            <div><span className="micro-label">INDUSTRY</span><strong>Not provided in report</strong></div>
            <div><span className="micro-label">WEBSITE</span><strong>{companyWebsite ? (websiteHref ? <a href={websiteHref} target="_blank" rel="noopener noreferrer">Open website <ExternalLink size={12} /></a> : companyWebsite) : "Not provided"}</strong></div>
          </div>
        </div>
      </section>
    );
  }

  function analyticsPanel() {
    return (
      <div className="analytics-grid">
        <section className="panel analytics-panel">
          <div className="panel-title-row"><div><h3>Research coverage</h3><p>Verified findings across the planned intelligence sections</p></div><BookOpen size={17} /></div>
          {verifiedClaims > 0 ? <div className="coverage-chart">
            {sectionEntries.map((section) => <div className="coverage-row" key={section.key}><span>{section.title}</span><div className="bar-track"><div className="bar-fill" style={{ width: `${maxSectionClaims ? section.claims.length / maxSectionClaims * 100 : 0}%` }} /></div><strong>{section.claims.length}</strong></div>)}
            <div className="chart-footnote">{sectionsCovered} of {sections.length} sections contain citation-backed findings.</div>
          </div> : <div className="chart-empty"><Database size={17} /><span>No section coverage data is available yet.</span></div>}
        </section>
        <section className="panel analytics-panel">
          <div className="panel-title-row"><div><h3>Source landscape</h3><p>Collected sources grouped by domain</p></div><Globe2 size={17} /></div>
          {sourceList.length > 0 ? <div className="domain-chart">
            {domainCounts.map(([domain, count]) => <div className="domain-row" key={domain}><div className="domain-head"><span title={domain}>{domain}</span><strong>{count}</strong></div><div className="bar-track"><div className="bar-fill bar-cyan" style={{ width: `${maxDomainCount ? count / maxDomainCount * 100 : 0}%` }} /></div></div>)}
            <div className="chart-footnote">Domain groups are derived from source URLs returned by the API.</div>
          </div> : <div className="chart-empty"><Database size={17} /><span>No source distribution data is available yet.</span></div>}
        </section>
      </div>
    );
  }

  function dashboardView() {
    if (!report) return (
      <>
        <section className="welcome-hero">
          <div className="hero-orb orb-one" /><div className="hero-orb orb-two" />
          <div className="hero-content"><div className="eyebrow"><Sparkles size={13} /> INTELLIGENCE, BACKED BY EVIDENCE</div><h2>Clarity on the companies<br /><span>shaping your world.</span></h2><p>Investigate a company through verified claims, traceable sources, and a research report built for confident decisions.</p><div className="hero-note"><ShieldCheck size={15} /> Every finding links back to its source.</div></div>
          <div className="hero-illustration" aria-hidden="true"><div className="orbit orbit-a" /><div className="orbit orbit-b" /><div className="orbit-center"><Activity size={31} /></div><span className="orbit-dot dot-a" /><span className="orbit-dot dot-b" /><span className="orbit-dot dot-c" /></div>
        </section>
        {researchForm()}
        {progressPanel()}
        {identityOutcomeCard()}
        <section className="empty-workspace panel"><div className="empty-icon"><FileSearch size={20} /></div><div><strong>{result ? "No report was returned" : "Your intelligence dashboard is ready"}</strong><p>{result ? textFrom(result.message, "The research run did not include a report. Review the identity resolution above or try again with the official company website.") : "Start an investigation to see a company profile, evidence coverage, source analysis, and verified findings here."}</p></div><button className="text-button" onClick={() => navigate("research")}>{result ? "Try another search" : "Open research"} <ArrowRight size={14} /></button></section>
      </>
    );

    return (
      <>
        {isPartial && <div className="partial-banner"><AlertCircle size={16} /><div><strong>Partial report</strong><span>Some planned research steps did not complete. Findings shown below are the citation-backed information returned.</span></div></div>}
        {companyOverview()}
        <section className="metrics-grid">
          {metricCard("Sources collected", sourcesCollected, `${numberValue(summary?.successful_sources) ?? sourceList.filter((source) => source.retrieval_status === "success").length} successfully retrieved`, Database, "purple")}
          {metricCard("Verified claims", verifiedClaims, "Supported with source citations", ShieldCheck, "green")}
          {metricCard("Conflicts detected", conflictsDetected, conflictsDetected === 1 ? "Needs review" : "Across researched claims", ShieldAlert, conflictsDetected ? "amber" : "blue")}
          {metricCard("Sections covered", sectionsCovered, `of ${sections.length} report sections`, BookOpen, "blue")}
        </section>
        {progressPanel()}
        {analyticsPanel()}
        <section className="panel report-preview">
          <div className="panel-title-row"><div><div className="eyebrow">INTELLIGENCE BRIEF</div><h3>Research findings</h3><p>Evidence-backed highlights from the latest investigation</p></div><button className="secondary-button" onClick={() => navigate("reports")}>Open full report <ArrowRight size={14} /></button></div>
          {sectionEntries.filter((section) => section.claims.length > 0).slice(0, 3).map((section) => <div className="preview-section" key={section.key}><div className="preview-label"><section.icon size={14} /> {section.title}</div>{section.claims.slice(0, 2).map((claim, index) => <p key={String(claim.claim_id ?? index)}>{textFrom(claim.statement, "Finding not available.")}</p>)}</div>)}
          {verifiedClaims === 0 && <div className="chart-empty"><AlertCircle size={16} /><span>The report did not include citation-backed findings.</span></div>}
          <button className="all-findings-link" onClick={() => navigate("reports")}>Review all eight research sections <ArrowRight size={14} /></button>
        </section>
        {conflictList.length > 0 && <section className="conflict-overview panel"><div className="panel-title-row"><div><h3><ShieldAlert size={17} /> Conflicts for review</h3><p>Conflicting claims are surfaced together; neither is treated as correct.</p></div><span className="conflict-count">{conflictList.length}</span></div>{conflictList.slice(0, 2).map((conflict, index) => <div className="conflict-summary" key={`${textFrom(conflict.topic, "conflict")}-${index}`}><span className={`severity severity-${textFrom(conflict.severity, "medium").toLowerCase()}`}>{textFrom(conflict.severity, "Review")}</span><div><strong>{textFrom(conflict.topic, "Unspecified conflict")}</strong><p>{textFrom(conflict.explanation, "The report marked claims for review.")}</p></div></div>)}</section>}
      </>
    );
  }

  function researchView() {
    return <><div className="view-intro"><div className="eyebrow">RESEARCH WORKSPACE</div><h2>Investigate a company</h2><p>Submit a company profile request and follow the live orchestration status as the backend gathers sources and verifies claims.</p></div>{researchForm()}{progressPanel()}{identityOutcomeCard()}{job && <section className="panel job-details"><div className="panel-title-row"><div><h3>Investigation status</h3><p>Background job updates from the research API</p></div><span className={`status-pill status-${job.status}`}>{job.status}</span></div><div className="job-timeline"><div className={`timeline-mark ${job.status !== "failed" ? "done" : "failed"}`}>{job.status === "failed" ? <AlertCircle size={14} /> : <CheckCircle2 size={14} />}</div><div><strong>{textFrom(job.stage, job.status)}</strong><p>{textFrom(job.message, "The server has not sent a progress message.")}</p></div></div><div className="detail-grid"><div><span>Job ID</span><strong>{job.job_id}</strong></div><div><span>Research run</span><strong>{job.run_id ?? "Not assigned yet"}</strong></div></div></section>}{result && report && <button className="primary-button report-jump" onClick={() => navigate("reports")}>View completed report <ArrowRight size={15} /></button>}</>;
  }

  function reportsView() {
    const reportLibrary = <section className="panel" style={{ marginBottom: 22 }}>
      <div className="panel-title-row">
        <div><h3>Saved reports</h3><p>Reports are loaded from the backend database and remain available after refresh.</p></div>
        <button className="secondary-button" onClick={() => { setReportsLoading(true); void refreshSavedReports().finally(() => setReportsLoading(false)); }} disabled={reportsLoading}>
          {reportsLoading ? <Loader2 className="spin" size={14} /> : <History size={14} />} Refresh
        </button>
      </div>
      {reportsError && <div className="missing-note" role="alert">{reportsError}</div>}
      {savedReports.length ? <div className="history-list">
        {savedReports.map((item) => <article className="history-card" key={item.run_id}>
          <div className="history-icon"><FileText size={17} /></div>
          <div className="history-content">
            <div className="history-title-row"><h3>{item.company_name}</h3><span className={`status-pill ${item.is_partial ? "status-running" : "status-supported"}`}>{item.is_partial ? "Partial" : item.status}</span></div>
            <p>{item.website || "Website not provided"}{item.country ? ` · ${item.country}` : ""}</p>
            <div className="history-meta">
              <span>{item.claims_count} claims</span><span>{item.sources_count} sources</span>
              <span><Clock3 size={12} /> {item.completed_at || item.created_at ? new Date(item.completed_at || item.created_at || "").toLocaleString() : "Date unavailable"}</span>
            </div>
            <small>Run · {item.run_id}</small>
          </div>
          <button className="secondary-button" onClick={() => void openSavedReport(item.run_id)} disabled={openingReportId !== null}>
            {openingReportId === item.run_id ? <Loader2 className="spin" size={14} /> : <ArrowUpRight size={14} />} Open
          </button>
        </article>)}
      </div> : <div className="chart-empty"><Database size={17} /><span>{reportsLoading ? "Loading saved reports…" : "No saved reports found in the database yet."}</span></div>}
    </section>;

    if (!report) return <>{reportLibrary}{identityOutcomeCard()}<div className="empty-state panel"><div className="empty-icon"><FileText size={21} /></div><h2>{result ? "No report was generated" : "No report available yet"}</h2><p>{result ? textFrom(result.message, "This research result did not include a structured report.") : "Run company research to generate a structured intelligence report. Reports are built from claims that have supporting citations."}</p><button className="primary-button" onClick={() => navigate("research")}>{result ? "Try another investigation" : "Start research"} <ArrowRight size={15} /></button></div></>;
    const reportGenerated = stringValue(runData?.generated_at);
    const conflictDetection = record(report?.conflict_detection);
    const conflictUnavailable = (stringValue(conflictDetection?.status) ?? "").includes("unavailable");
    const conflictIncomplete = conflictDetection?.complete === false
      || conflictUnavailable
      || conflictDetection?.status === "incomplete"
      || report?.conflict_detection_status === "incomplete";
    return <>
      {reportLibrary}
      {isPartial && <div className="partial-banner"><AlertCircle size={16} /><div><strong>Partial report</strong><span>Some planned research steps did not complete; missing sections are identified below.</span></div></div>}
      {conflictIncomplete && <div className="partial-banner"><AlertCircle size={16} /><div><strong>{conflictUnavailable ? "Original conflict results unavailable" : "Conflict analysis incomplete"}</strong><span>{conflictUnavailable ? "This historical report was rebuilt from saved claims and sources. The original conflict results were not persisted, so this report cannot confirm whether conflicts were detected." : "Some claim batches could not be checked for conflicts. No-conflict conclusions cannot be drawn from this run."}</span></div></div>}
      <section className="report-masthead">
        <div className="report-masthead-top">
          <div>
            <div className="eyebrow">COMPANY INTELLIGENCE DOSSIER</div>
            <h2>{companyName}</h2>
            <p>{companyWebsite || "Company website not provided"}{companyCountry ? ` · ${companyCountry}` : ""}</p>
          </div>
          <div className="report-export-actions">
            <button className="secondary-button export-button" onClick={handleExportPdf}><FileText size={15} /> Export PDF</button>
            <button className="primary-button export-button" onClick={handleExport}><ArrowDownToLine size={16} /> Export JSON</button>
          </div>
        </div>
        <div className="report-masthead-meta">
          <span><small>REPORT STATUS</small><strong>{textFrom(runData?.status, textFrom(result?.status, "Completed"))}</strong></span>
          <span><small>GENERATED</small><strong>{reportGenerated ? new Date(reportGenerated).toLocaleString() : "Not provided"}</strong></span>
          <span><small>RESEARCH RUN</small><strong>{textFrom(runData?.run_id, textFrom(result?.run_id, job?.run_id ?? "Not available"))}</strong></span>
        </div>
      </section>

      <section className="report-overview-grid">
        <article className="report-executive panel">
          <div className="report-block-label"><BookOpen size={14} /> EXECUTIVE BRIEF</div>
          <h3>Research at a glance</h3>
          <p>{verifiedClaims > 0
            ? `This dossier brings together ${formatCount(verifiedClaims)} citation-backed claims from ${formatCount(numberValue(summary?.successful_sources) ?? sourceList.filter((source) => source.retrieval_status === "success").length)} successfully retrieved sources across ${sectionsCovered} research sections.`
            : "The research run did not return citation-backed claims. Review the section notes for missing information."}</p>
          {numberValue(summary?.claims_without_citations_excluded) !== null && numberValue(summary?.claims_without_citations_excluded) !== 0 && <small>{formatCount(numberValue(summary?.claims_without_citations_excluded))} claims were excluded because a valid citation was unavailable.</small>}
        </article>
        <div className="report-stat-stack">
          <div className="report-stat"><span>CLAIMS</span><strong>{formatCount(verifiedClaims)}</strong><small>Included in this report</small></div>
          <div className="report-stat"><span>SOURCES</span><strong>{formatCount(sourcesCollected)}</strong><small>{formatCount(numberValue(summary?.successful_sources) ?? sourceList.filter((source) => source.retrieval_status === "success").length)} retrieved successfully</small></div>
          <div className="report-stat"><span>CONFLICTS</span><strong>{conflictIncomplete ? "—" : formatCount(conflictsDetected)}</strong><small>{conflictIncomplete ? "Analysis incomplete" : conflictsDetected ? "Require review" : "None detected"}</small></div>
        </div>
      </section>

      {conflictList.length > 0 && <section className="conflicts-panel"><div className="conflicts-heading"><div className="conflict-heading-icon"><ShieldAlert size={18} /></div><div><h3>Conflicts & discrepancies</h3><p>{conflictList.length} item{conflictList.length === 1 ? "" : "s"} require review. The system does not choose which source is correct.</p></div></div>{conflictList.map((conflict, index) => <article className="conflict-card" key={`${textFrom(conflict.topic, "conflict")}-${index}`}><div className="conflict-card-head"><div><span className={`severity severity-${textFrom(conflict.severity, "medium").toLowerCase()}`}>{textFrom(conflict.severity, "Review")}</span><h4>{textFrom(conflict.topic, "Unspecified conflict")}</h4></div><span className="conflict-reference">Review claims together</span></div><p className="conflict-explanation">{textFrom(conflict.explanation, "The report did not include a conflict explanation.")}</p><div className="conflict-evidence-grid">{getConflictClaims(conflict).map((conflictClaim, claimIndex) => <div className="conflict-evidence" key={`${String(conflictClaim.id ?? claimIndex)}`}><strong>{textFrom(conflictClaim.statement, `Claim ${claimIndex + 1}`)}</strong>{list(conflictClaim.evidence).map((evidenceValue, evidenceIndex) => { const evidence = record(evidenceValue); const href = safeExternalUrl(evidence?.url); return <div className="conflict-source" key={evidenceIndex}><p>{textFrom(evidence?.evidence_text, "Evidence text not provided.")}</p>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{textFrom(evidence?.title, new URL(href).hostname)} <ExternalLink size={12} /></a> : <span>Source URL unavailable</span>}</div>; })}</div>)}</div></article>)}</section>}

      <div className="report-document-heading">
        <div><div className="eyebrow">THE INTELLIGENCE DOCUMENT</div><h3>Research findings</h3><p>Navigate by topic. Open evidence only when you need to inspect the underlying sources.</p></div>
        <span className="section-count">{sectionsCovered} / {sections.length} sections covered</span>
      </div>
      <div className="report-document-layout">
        <nav className="report-toc" aria-label="Report sections">
          <span className="report-toc-label">CONTENTS</span>
          {sectionEntries.map((section, index) => (
            <a href={`#report-${section.key}`} key={section.key}>
              <span className="toc-index">{String(index + 1).padStart(2, "0")}</span>
              <span>{section.title}</span>
              <small>{section.claims.length}</small>
            </a>
          ))}
          <div className="toc-footer"><ShieldCheck size={13} /> Source-linked findings</div>
        </nav>
        <div className="report-sections-editorial">{sectionEntries.map(sectionRenderer)}</div>
      </div>
      <div className="report-footer-note"><ShieldCheck size={15} /><span>Verification labels describe the assessment returned by the research pipeline. Inspect citations before relying on consequential claims. Missing information does not establish that a fact or risk does not exist.</span></div>
    </>;
  }

  function sourcesView() {
    return <><div className="view-intro"><div className="eyebrow">SOURCE LIBRARY</div><h2>Research sources</h2><p>Every source returned with the report, with retrieval status and a direct link to the original material.</p></div>{sourceList.length ? <><div className="sources-summary"><div><strong>{formatCount(sourcesCollected)}</strong><span>Total sources</span></div><div><strong>{formatCount(numberValue(summary?.successful_sources) ?? sourceList.filter((source) => source.retrieval_status === "success").length)}</strong><span>Retrieved successfully</span></div><div><strong>{domainCounts.length}</strong><span>Domains represented</span></div></div><section className="source-list">{filteredSources.map((source, index) => { const href = safeExternalUrl(source.url); const status = textFrom(source.retrieval_status, "unknown"); return <article className="source-card panel" key={String(source.source_id ?? index)}><div className="source-number">{String(index + 1).padStart(2, "0")}</div><div className="source-card-content"><div className="source-domain"><Globe2 size={13} /> {sourceDomain(source)}</div><h3>{textFrom(source.title, sourceDomain(source))}</h3><div className="source-meta"><span className={`retrieval-indicator ${status === "success" ? "success" : "pending"}`}><span /> {status.replaceAll("_", " ")}</span>{typeof source.source_id === "number" && <span>Source ID · {source.source_id}</span>}</div></div>{href ? <a className="source-open" href={href} target="_blank" rel="noopener noreferrer" aria-label={`Open ${textFrom(source.title, "source")}`}><ExternalLink size={17} /></a> : <span className="source-open disabled" title="Source URL unavailable"><Link2 size={16} /></span>}</article>; })}{filteredSources.length === 0 && <div className="empty-state panel"><p>No sources match “{searchQuery}”.</p></div>}</section></> : <div className="empty-state panel"><div className="empty-icon"><Globe2 size={21} /></div><h2>No source library yet</h2><p>When research returns a report, collected source records will appear here with their retrieval status.</p><button className="primary-button" onClick={() => navigate("research")}>Start research <ArrowRight size={15} /></button></div>}</>;
  }

  function evidenceView() {
    return <><div className="view-intro"><div className="eyebrow">CLAIM-LEVEL DETAIL</div><h2>Evidence explorer</h2><p>Review each included claim, its verification status, confidence, supporting evidence, and any detected contradictions.</p></div>{allClaims.length ? <div className="evidence-list">{filteredClaims.map((claim, index) => {
      const citations = getCitations(claim);
      const claimId = claim.claim_id;
      const conflicted = (typeof claimId === "string" || typeof claimId === "number") && conflictClaimIds.has(String(claimId));
      return <article className="evidence-card panel" key={String(claimId ?? index)}><div className="evidence-card-top"><span className="evidence-section-tag">{claim.sectionTitle}</span><div className="evidence-badges"><span className="finding-status"><CheckCircle2 size={13} /> {textFrom(claim.verification_status, "Verified")}</span>{formatConfidence(claim.confidence) && <span className="confidence">{formatConfidence(claim.confidence)}</span>}</div></div><h3>{textFrom(claim.statement, "Finding text was not included.")}</h3>{conflicted && <div className="inline-conflict"><ShieldAlert size={14} /> Related to a detected contradiction. See the report conflict review.</div>}<div className="evidence-sources">{citations.map((citation, citationIndex) => { const href = safeExternalUrl(citation.url); return <div className="evidence-source" key={`${String(citation.source_id ?? citationIndex)}-${citationIndex}`}><div className="evidence-source-mark"><Link2 size={14} /></div><div><p>{textFrom(citation.evidence, "Supporting evidence unavailable.")}</p>{href ? <a href={href} target="_blank" rel="noopener noreferrer">{textFrom(citation.title, new URL(href).hostname)} <ExternalLink size={12} /></a> : <span className="unavailable-link">Source URL unavailable</span>}</div></div>; })}{citations.length === 0 && <div className="missing-note">No supporting evidence was included for this claim.</div>}</div></article>;
    })}{filteredClaims.length === 0 && <div className="empty-state panel"><p>No claims match “{searchQuery}”.</p></div>}</div> : <div className="empty-state panel"><div className="empty-icon"><FileSearch size={21} /></div><h2>No evidence to explore</h2><p>Claim-level evidence will appear here after the research API returns citation-backed findings.</p><button className="primary-button" onClick={() => navigate("research")}>Start research <ArrowRight size={15} /></button></div>}</>;
  }

  function historyView() {
    return <><div className="view-intro"><div className="eyebrow">RECENT ACTIVITY</div><h2>Research history</h2><p>Research jobs submitted during this workspace session, with their latest status received from the backend.</p></div>{historyItems.length ? <section className="history-list">{filteredHistory.map((item) => <article className="history-card panel" key={item.jobId}><div className={`history-icon status-icon-${item.status}`}><FileClock size={17} /></div><div className="history-content"><div className="history-title-row"><h3>{item.company}</h3><span className={`status-pill status-${item.status}`}>{item.status}</span></div><p>{item.message}</p><div className="history-meta"><span><Clock3 size={12} /> {new Date(item.updatedAt).toLocaleString()}</span><span>Stage · {item.stage}</span>{item.runId && <span>Run · {item.runId}</span>}</div></div>{item.jobId === jobId && item.status === "completed" && <button className="icon-button" onClick={() => navigate("reports")} aria-label="View latest report"><ArrowUpRight size={17} /></button>}</article>)}{filteredHistory.length === 0 && <div className="empty-state panel"><p>No history entries match “{searchQuery}”.</p></div>}</section> : <div className="empty-state panel"><div className="empty-icon"><History size={21} /></div><h2>No investigations yet</h2><p>Submitted research jobs will appear here as they move through queued, running, completed, or failed states.</p><button className="primary-button" onClick={() => navigate("research")}>Start research <ArrowRight size={15} /></button></div>}</>;
  }

  function settingsView() {
    return <><div className="view-intro"><div className="eyebrow">WORKSPACE</div><h2>Connection settings</h2><p>InsightIQ uses the configured research API for health checks, company research, and background job updates.</p></div><section className="panel settings-card"><div className="settings-row"><div className="settings-icon"><Activity size={17} /></div><div className="settings-copy"><strong>Research backend</strong><p>API endpoint used by this workspace</p></div><span className={`connection-chip ${backendOnline ? "online" : "offline"}`}><span />{backendChecking ? "Checking" : backendOnline ? "Connected" : "Offline"}</span></div><div className="settings-value"><span>API base URL</span><code>{API_URL}</code></div><div className="settings-note"><ShieldCheck size={15} /><span>The dashboard checks the backend health endpoint automatically and keeps the current connection state visible in the sidebar.</span></div></section><section className="panel settings-card"><div className="settings-row"><div className="settings-icon"><Database size={17} /></div><div className="settings-copy"><strong>Research data</strong><p>Reports and evidence are supplied by the research API.</p></div></div><div className="settings-note"><AlertCircle size={15} /><span>Saved reports and their source-backed evidence are loaded from the backend database and remain available after browser refresh. Research job activity is still session-based.</span></div></section></>;
  }

  const isEvidencePage = page === "sources" || page === "evidence" || page === "history";
  const pageFilterPlaceholder = page === "sources" ? "Filter sources" : page === "history" ? "Filter activity" : "Filter claims & citations";

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileNavOpen ? "mobile-open" : ""}`}>
        <div className="brand-row"><div className="brand-mark"><Activity size={19} /></div><div className="brand-copy"><strong>InsightIQ</strong><span>Company intelligence</span></div><button className="mobile-close icon-button" onClick={() => setMobileNavOpen(false)} aria-label="Close navigation"><X size={18} /></button></div>
        <div className="workspace-chip"><span className="workspace-avatar">I</span><span><strong>Intelligence workspace</strong><small>Research desk</small></span><ChevronDown size={14} /></div>
        <div className="sidebar-label">WORKSPACE</div>
        <nav className="main-nav" aria-label="Main navigation">{navItems.map((item) => { const Icon = item.icon; return <button className={`nav-item ${page === item.key ? "active" : ""}`} key={item.key} onClick={() => navigate(item.key)}><Icon size={17} /><span>{item.label}</span>{item.key === "reports" && (report || savedReports.length > 0) && <span className="nav-indicator" />}</button>; })}</nav>
        <div className="sidebar-bottom"><div className="connection-card"><div className={`connection-dot ${backendOnline ? "" : "offline"}`} /><div><strong>{backendChecking ? "Connecting to API" : backendOnline ? "Backend connected" : "Backend offline"}</strong><small>{backendOnline ? API_URL.replace(/^https?:\/\//, "") : "Check your local API service"}</small></div></div><div className="sidebar-version"><span>INSIGHTIQ</span><span>·</span><span>RESEARCH DESK</span></div></div>
      </aside>
      {mobileNavOpen && <button className="mobile-scrim" aria-label="Close navigation" onClick={() => setMobileNavOpen(false)} />}
      <main className="main-content">
        <header className="topbar"><div className="topbar-left"><button className="mobile-menu icon-button" onClick={() => setMobileNavOpen(true)} aria-label="Open navigation"><Menu size={19} /></button><div><div className="breadcrumb">WORKSPACE <span>/</span> {page.toUpperCase()}</div><h1>{pageTitles[page]}</h1></div></div><div className="topbar-tools">{isEvidencePage && <label className="global-search"><Search size={15} /><input aria-label={pageFilterPlaceholder} value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder={pageFilterPlaceholder} />{searchQuery && <button onClick={() => setSearchQuery("")} aria-label="Clear search"><X size={14} /></button>}</label>}<div className="topbar-connection"><span className={`connection-dot ${backendOnline ? "" : "offline"}`} />{backendChecking ? "Checking" : backendOnline ? "API online" : "API offline"}</div></div></header>
        <div className="page-content">
          {page === "dashboard" && dashboardView()}
          {page === "research" && researchView()}
          {page === "reports" && reportsView()}
          {page === "evidence" && evidenceView()}
          {page === "sources" && sourcesView()}
          {page === "history" && historyView()}
          {page === "settings" && settingsView()}
          <footer className="page-footer"><span>InsightIQ</span><span className="footer-dot">·</span><span>Evidence-led company intelligence</span><span className="footer-spacer" /><span>Research desk</span></footer>
        </div>
      </main>
    </div>
  );
}

export default App;
