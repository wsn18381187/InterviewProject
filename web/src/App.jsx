import React, { useEffect, useRef, useState } from 'react'
import { apiFetch, downloadCsv } from './api.js'

const ACTORS = [
  { email: 'alice@east.test', label: 'Alice East', tenant: 'East', timezone: 'Australia/Sydney' },
  { email: 'bob@west.test', label: 'Bob West', tenant: 'West', timezone: 'Australia/Perth' },
]

const PAGE_SIZE = 20
const EMPTY_BULK = { busy: false, error: null, result: null, key: null }

function statusBadge(status) {
  return <span className={`badge ${status}`}>{status}</span>
}

function reasonLabel(reason) {
  if (reason === 'incomplete_enrollment') return 'Enrollment incomplete'
  if (reason === 'already_certified') return 'Already certified'
  if (reason === 'issuance_error') return 'Issuance failed'
  return reason || '—'
}

export default function App() {
  const [actorEmail, setActorEmail] = useState(ACTORS[0].email)
  const actor = ACTORS.find((item) => item.email === actorEmail) || ACTORS[0]

  const [view, setView] = useState('certificates')
  const [me, setMe] = useState(null)

  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [sort, setSort] = useState('issueDate')
  const [direction, setDirection] = useState('desc')
  const [list, setList] = useState({ loading: true, error: null, data: null })
  const [refreshKey, setRefreshKey] = useState(0)

  const [exportState, setExportState] = useState({ busy: false, message: null, error: null })

  const [courses, setCourses] = useState({ loading: true, error: null, items: [] })
  const [coursesKey, setCoursesKey] = useState(0)
  const [selectedCourse, setSelectedCourse] = useState('')
  const [bulk, setBulk] = useState(EMPTY_BULK)

  const [detail, setDetail] = useState({
    open: false,
    id: null,
    loading: false,
    error: null,
    certificate: null,
  })
  const [revoking, setRevoking] = useState(false)
  const detailRequest = useRef(0)

  useEffect(() => {
    apiFetch('/api/me', { actor: actorEmail })
      .then(setMe)
      .catch(() => setMe(null))
  }, [actorEmail])

  useEffect(() => {
    setMe(null)
    setList({ loading: true, error: null, data: null })
    setCourses({ loading: true, error: null, items: [] })
    setSearchInput('')
    setSearch('')
    setPage(1)
    setSort('issueDate')
    setDirection('desc')
    setDetail({ open: false, id: null, loading: false, error: null, certificate: null })
    setSelectedCourse('')
    setBulk(EMPTY_BULK)
    setExportState({ busy: false, message: null, error: null })
  }, [actorEmail])

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchInput.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    const controller = new AbortController()
    setList((previous) => ({ ...previous, loading: true, error: null }))
    const params = new URLSearchParams({
      search,
      page: String(page),
      pageSize: String(PAGE_SIZE),
      sort,
      direction,
    })
    apiFetch(`/api/certificates?${params}`, { actor: actorEmail, signal: controller.signal })
      .then((data) => setList({ loading: false, error: null, data }))
      .catch((error) => {
        if (error.name === 'AbortError') return
        setList({ loading: false, error, data: null })
      })
    return () => controller.abort()
  }, [actorEmail, search, page, sort, direction, refreshKey])

  useEffect(() => {
    const controller = new AbortController()
    setCourses((previous) => ({ ...previous, loading: true, error: null }))
    apiFetch('/api/courses', { actor: actorEmail, signal: controller.signal })
      .then((data) => setCourses({ loading: false, error: null, items: data.items }))
      .catch((error) => {
        if (error.name === 'AbortError') return
        setCourses({ loading: false, error, items: [] })
      })
    return () => controller.abort()
  }, [actorEmail, coursesKey])

  function changeSort(field) {
    if (sort === field) {
      setDirection((current) => (current === 'asc' ? 'desc' : 'asc'))
    } else {
      setSort(field)
      setDirection('asc')
    }
    setPage(1)
  }

  function openDetail(id) {
    const requestId = ++detailRequest.current
    setDetail({ open: true, id, loading: true, error: null, certificate: null })
    apiFetch(`/api/certificates/${id}`, { actor: actorEmail })
      .then((certificate) => {
        if (requestId !== detailRequest.current) return
        setDetail({ open: true, id, loading: false, error: null, certificate })
      })
      .catch((error) => {
        if (requestId !== detailRequest.current) return
        setDetail({ open: true, id, loading: false, error, certificate: null })
      })
  }

  function closeDetail() {
    detailRequest.current += 1
    setDetail({ open: false, id: null, loading: false, error: null, certificate: null })
  }

  async function revokeCertificate() {
    if (!detail.certificate || revoking) return
    const certificate = detail.certificate
    const confirmed = window.confirm(
      `Revoke ${certificate.serialNumber}? This changes the status to revoked and writes an audit event.`,
    )
    if (!confirmed) return

    setRevoking(true)
    try {
      const result = await apiFetch(`/api/certificates/${certificate.id}/revoke`, {
        actor: actorEmail,
        method: 'POST',
      })
      setDetail((current) => ({ ...current, error: null, certificate: result.certificate }))
      setRefreshKey((key) => key + 1)
    } catch (error) {
      setDetail((current) => ({ ...current, error }))
    } finally {
      setRevoking(false)
    }
  }

  async function exportCsv() {
    if (exportState.busy) return
    setExportState({ busy: true, message: null, error: null })
    try {
      const params = new URLSearchParams({ search, sort, direction })
      await downloadCsv(`/api/certificates/export?${params}`, actorEmail)
      setExportState({ busy: false, message: 'CSV downloaded.', error: null })
    } catch (error) {
      setExportState({ busy: false, message: null, error })
    }
  }

  async function issueCertificates() {
    if (!selectedCourse || bulk.busy) return
    const key =
      bulk.key ||
      (globalThis.crypto?.randomUUID ? globalThis.crypto.randomUUID() : `key-${Date.now()}-${Math.random()}`)

    setBulk((current) => ({ ...current, busy: true, error: null, key }))
    try {
      const result = await apiFetch('/api/certificates/bulk-issue', {
        actor: actorEmail,
        method: 'POST',
        body: { courseId: Number(selectedCourse) },
        idempotencyKey: key,
      })
      setBulk({ busy: false, error: null, result, key: null })
      setRefreshKey((current) => current + 1)
    } catch (error) {
      setBulk((current) => ({ ...current, busy: false, error, key }))
    }
  }

  const sortMark = (field) => (sort === field ? (direction === 'asc' ? '▲' : '▼') : '')

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">CA</div>
          <div>
            <div className="brand-title">Certificate Admin</div>
            <div className="brand-subtitle">Multi-tenant training platform</div>
          </div>
        </div>
        <div className="actor-box">
          <label htmlFor="actor">Acting admin</label>
          <select id="actor" value={actorEmail} onChange={(event) => setActorEmail(event.target.value)}>
            {ACTORS.map((item) => (
              <option key={item.email} value={item.email}>
                {item.label} — {item.tenant}
              </option>
            ))}
          </select>
          <span className="tenant-chip">
            {me ? me.tenant.name : actor.tenant} · {me ? me.tenant.timezone : actor.timezone}
          </span>
        </div>
      </header>

      <nav className="tabs" aria-label="Views">
        <button
          className={view === 'certificates' ? 'tab active' : 'tab'}
          onClick={() => setView('certificates')}
        >
          Certificates
        </button>
        <button
          className={view === 'bulk' ? 'tab active' : 'tab'}
          onClick={() => setView('bulk')}
        >
          Bulk issue
        </button>
        <div className="actor-hint">
          Actor identified by <code>X-Actor-Email</code>
        </div>
      </nav>

      <main className="main">
        {view === 'certificates' ? (
          <section className="panel">
            <div className="toolbar">
              <div>
                <h1>Certificates</h1>
                <p className="muted">
                  Search by learner name or serial number. Issue dates are tenant-local.
                </p>
              </div>
              <div className="toolbar-actions">
                <input
                  className="search"
                  type="search"
                  value={searchInput}
                  onChange={(event) => setSearchInput(event.target.value)}
                  placeholder="Search learner or serial…"
                  aria-label="Search certificates"
                />
                <button className="button secondary" onClick={exportCsv} disabled={exportState.busy}>
                  {exportState.busy ? 'Exporting…' : 'Export CSV'}
                </button>
              </div>
            </div>

            {exportState.error && (
              <div className="banner error">
                Export failed: {exportState.error.message}
                <button className="link-button" onClick={exportCsv}>
                  Retry
                </button>
              </div>
            )}
            {exportState.message && <div className="banner success">{exportState.message}</div>}

            {list.error ? (
              <div className="state error-state">
                <strong>Could not load certificates.</strong>
                <span>{list.error.message}</span>
                <button className="button" onClick={() => setRefreshKey((key) => key + 1)}>
                  Retry
                </button>
              </div>
            ) : !list.data && list.loading ? (
              <div className="state">
                <span className="spinner" /> Loading certificates…
              </div>
            ) : list.data && list.data.total === 0 ? (
              <div className="state empty-state">
                <strong>No certificates found.</strong>
                <span>
                  {search ? `Nothing matches “${search}”.` : 'This tenant has no certificates yet.'}
                </span>
              </div>
            ) : list.data ? (
              <>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>
                          <button className="sort-button" onClick={() => changeSort('learner')}>
                            Learner {sortMark('learner')}
                          </button>
                        </th>
                        <th>
                          <button className="sort-button" onClick={() => changeSort('course')}>
                            Course {sortMark('course')}
                          </button>
                        </th>
                        <th>
                          <button className="sort-button" onClick={() => changeSort('serial')}>
                            Serial {sortMark('serial')}
                          </button>
                        </th>
                        <th>
                          <button className="sort-button" onClick={() => changeSort('issueDate')}>
                            Issue date (local) {sortMark('issueDate')}
                          </button>
                        </th>
                        <th>Status</th>
                        <th aria-label="Actions" />
                      </tr>
                    </thead>
                    <tbody>
                      {list.data.items.map((item) => (
                        <tr key={item.id} onClick={() => openDetail(item.id)}>
                          <td>{item.learnerName}</td>
                          <td>{item.courseTitle}</td>
                          <td className="serial" title={item.serialNumber}>
                            {item.serialNumber}
                          </td>
                          <td
                            className="date-cell"
                            title={`UTC: ${item.issuedAtUtc} · local: ${item.localIssueDateTime}`}
                          >
                            {item.localIssueDate}
                          </td>
                          <td>{statusBadge(item.status)}</td>
                          <td>
                            <button
                              className="link-button"
                              onClick={(event) => {
                                event.stopPropagation()
                                openDetail(item.id)
                              }}
                            >
                              View
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {list.loading && <div className="refreshing">Refreshing…</div>}
                <div className="pagination">
                  <span>
                    Page {list.data.page} of {Math.max(list.data.totalPages, 1)} · {list.data.total} certificate
                    {list.data.total === 1 ? '' : 's'}
                  </span>
                  <div>
                    <button
                      className="button secondary"
                      disabled={page <= 1}
                      onClick={() => setPage((current) => Math.max(1, current - 1))}
                    >
                      Previous
                    </button>
                    <button
                      className="button secondary"
                      disabled={page >= list.data.totalPages}
                      onClick={() => setPage((current) => current + 1)}
                    >
                      Next
                    </button>
                  </div>
                </div>
              </>
            ) : (
              <div className="state">
                <span className="spinner" /> Loading certificates…
              </div>
            )}
          </section>
        ) : (
          <section className="panel">
            <h1>Bulk issue</h1>
            <p className="muted">
              Issue a certificate to every completed learner in a course. Incomplete and already-certified
              learners are skipped with a reason. Submissions are disabled while an operation is running.
            </p>

            {courses.error ? (
              <div className="state error-state">
                <strong>Could not load courses.</strong>
                <span>{courses.error.message}</span>
                <button className="button" onClick={() => setCoursesKey((key) => key + 1)}>
                  Retry
                </button>
              </div>
            ) : courses.loading ? (
              <div className="state">
                <span className="spinner" /> Loading courses…
              </div>
            ) : (
              <div className="bulk-form">
                <label htmlFor="course">Course</label>
                <select
                  id="course"
                  value={selectedCourse}
                  onChange={(event) => {
                    setSelectedCourse(event.target.value)
                    setBulk(EMPTY_BULK)
                  }}
                >
                  <option value="">Select a course…</option>
                  {courses.items.map((course) => (
                    <option key={course.id} value={course.id}>
                      {course.title} ({course.completedCount}/{course.learnerCount} completed)
                    </option>
                  ))}
                </select>
                <button
                  className="button primary"
                  onClick={issueCertificates}
                  disabled={!selectedCourse || bulk.busy}
                >
                  {bulk.busy
                    ? 'Issuing… do not resubmit'
                    : bulk.error && bulk.key
                      ? 'Retry same operation'
                      : 'Issue certificates'}
                </button>
              </div>
            )}

            {bulk.busy && (
              <div className="banner info">
                <span className="spinner" /> Operation in progress. The submit button is disabled to prevent a
                duplicate request.
              </div>
            )}
            {bulk.error && (
              <div className="banner error">
                {bulk.error.status === 409
                  ? 'This idempotency key is already bound to a different request (409).'
                  : `Bulk issue failed: ${bulk.error.message}`}
              </div>
            )}

            {bulk.result && (
              <div className="result">
                <div className="summary-grid">
                  <div className="summary-card">
                    <span className="summary-value">{bulk.result.summary.issued}</span>
                    <span className="summary-label">Issued</span>
                  </div>
                  <div className="summary-card">
                    <span className="summary-value">{bulk.result.summary.skipped}</span>
                    <span className="summary-label">Skipped</span>
                  </div>
                  <div className="summary-card">
                    <span className="summary-value">{bulk.result.summary.failed}</span>
                    <span className="summary-label">Failed</span>
                  </div>
                  <div className="summary-card">
                    <span className="summary-value">{bulk.result.summary.total}</span>
                    <span className="summary-label">Learners</span>
                  </div>
                </div>
                <p className="muted">
                  Operation <code>{bulk.result.operationId}</code> · {bulk.result.courseTitle}
                </p>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Learner</th>
                        <th>Outcome</th>
                        <th>Reason</th>
                        <th>Serial</th>
                      </tr>
                    </thead>
                    <tbody>
                      {bulk.result.outcomes.map((outcome) => (
                        <tr key={outcome.learnerId}>
                          <td>{outcome.learnerName}</td>
                          <td>
                            <span className={`badge outcome-${outcome.outcome}`}>{outcome.outcome}</span>
                          </td>
                          <td>{reasonLabel(outcome.reason)}</td>
                          <td className="serial">{outcome.serialNumber || '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </section>
        )}
      </main>

      <footer className="footer">
        Demo tenants: East (Australia/Sydney) and West (Australia/Perth). No login UI; the actor is selected
        above and sent as <code>X-Actor-Email</code>.
      </footer>

      {detail.open && (
        <div
          className="modal-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeDetail()
          }}
        >
          <div className="modal" role="dialog" aria-modal="true" aria-label="Certificate detail">
            <div className="modal-header">
              <div>
                <h2>Certificate detail</h2>
                {detail.certificate && <code>{detail.certificate.serialNumber}</code>}
              </div>
              <button className="icon-button" onClick={closeDetail} aria-label="Close">
                ×
              </button>
            </div>

            {detail.loading ? (
              <div className="state">
                <span className="spinner" /> Loading certificate…
              </div>
            ) : detail.error && !detail.certificate ? (
              <div className="state error-state">
                <strong>Could not load this certificate.</strong>
                <span>{detail.error.message}</span>
                <button className="button" onClick={() => openDetail(detail.id)}>
                  Retry
                </button>
              </div>
            ) : detail.certificate ? (
              <>
                <div className="detail-status">
                  {statusBadge(detail.certificate.status)}
                  <span className="muted">{detail.certificate.courseTitle}</span>
                </div>
                <dl className="detail-grid">
                  <div>
                    <dt>Learner</dt>
                    <dd>{detail.certificate.learnerName}</dd>
                  </div>
                  <div>
                    <dt>Course</dt>
                    <dd>{detail.certificate.courseTitle}</dd>
                  </div>
                  <div>
                    <dt>Tenant-local issue date</dt>
                    <dd>
                      {detail.certificate.localIssueDateTime} ({detail.certificate.tenantTimezone})
                    </dd>
                  </div>
                  <div>
                    <dt>UTC timestamp</dt>
                    <dd className="serial">{detail.certificate.issuedAtUtc}</dd>
                  </div>
                  <div>
                    <dt>Issued by</dt>
                    <dd>{detail.certificate.issuedBy}</dd>
                  </div>
                  <div>
                    <dt>Revoked</dt>
                    <dd>
                      {detail.certificate.revokedAtUtc
                        ? `${detail.certificate.revokedAtUtc} by ${detail.certificate.revokedBy}`
                        : '—'}
                    </dd>
                  </div>
                </dl>

                <h3>Audit events</h3>
                <div className="audit-list">
                  {detail.certificate.auditEvents.map((event) => (
                    <div className="audit-row" key={event.id}>
                      <span className={`badge outcome-${event.action === 'issuance' ? 'issued' : 'failed'}`}>
                        {event.action}
                      </span>
                      <span>{event.actorEmail}</span>
                      <span className="muted serial">{event.createdAtUtc}</span>
                    </div>
                  ))}
                </div>

                {detail.error && (
                  <div className="banner error">Revocation failed: {detail.error.message}</div>
                )}

                <div className="modal-footer">
                  <button className="button secondary" onClick={closeDetail}>
                    Close
                  </button>
                  {detail.certificate.status === 'active' ? (
                    <button className="button danger" onClick={revokeCertificate} disabled={revoking}>
                      {revoking ? 'Revoking…' : 'Revoke certificate'}
                    </button>
                  ) : (
                    <span className="muted">This certificate is already revoked; no further audit event is written.</span>
                  )}
                </div>
              </>
            ) : null}
          </div>
        </div>
      )}
    </div>
  )
}
