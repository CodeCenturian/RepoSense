import { Check, ChevronDown, CircleAlert, ListChecks, LoaderCircle } from "lucide-react";
import type { TraceEvent } from "../page";

interface TracePanelProps {
  trace: TraceEvent[];
  traceExpanded: boolean;
  onToggle: () => void;
  isLoading?: boolean;
  failed?: boolean;
}

export default function TracePanel({ trace, traceExpanded, onToggle, isLoading, failed }: TracePanelProps) {
  return (
    <div className="activity">
      <button className="activity-toggle" type="button" aria-expanded={traceExpanded} onClick={onToggle}>
        <ListChecks size={15} /> Activity <ChevronDown size={14} />
      </button>
      {traceExpanded && (
        <ul aria-live="polite">
          {trace.map((event, index) => (
            <li key={index}>
              {isLoading && index === trace.length - 1
                ? <LoaderCircle className="spin" size={14} />
                : failed && index === trace.length - 1 ? <CircleAlert size={14} /> : <Check size={14} />}
              <span><strong>{event.node || event.tool || event.type}</strong>{event.message && <> · {event.message}</>}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
