import { Info } from "lucide-react";

export default function DisclaimerBanner({ compact = false }) {
  return (
    <div className={`disclaimer ${compact ? "compact" : ""}`} role="note">
      <Info size={16} aria-hidden="true" />
      <span>
        <strong>AI-assisted tool for research and education.</strong> Findings require clinician review and are not
        a medical diagnosis.
      </span>
    </div>
  );
}
