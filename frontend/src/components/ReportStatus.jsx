/* The survey person's view of an Admin's decision on their feedback: only feedback an Admin
   approved goes into the consolidated reports. (A rejection has its own card on the page.) */
export default function ReportStatus({ status, approval }) {
  if (!status || status === "draft" || status === "rejected") return null;
  return (
    <div className="report-status">
      {approval ? (
        <span className="status-chip is-ok">Approved{approval.by ? ` by ${approval.by}` : ""}</span>
      ) : (
        <span className="status-chip is-warn">Waiting for Admin approval</span>
      )}
    </div>
  );
}
