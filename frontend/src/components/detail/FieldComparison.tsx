import type { FieldProvenance } from "../../types/api";
import { formatValue } from "../../utils/format";
import { ComparisonBadge } from "../Badges";

const SOURCE_LABEL = { crm: "CRM", calendar: "Calendar", both: "Both" } as const;

export function FieldComparison({ fields, timeZone }: { fields: FieldProvenance[]; timeZone: string }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-slate-200">
      <table className="min-w-full text-sm">
        <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
          <tr>
            <th scope="col" className="px-3 py-2">Field</th>
            <th scope="col" className="px-3 py-2">CRM</th>
            <th scope="col" className="px-3 py-2">Calendar</th>
            <th scope="col" className="px-3 py-2">Selected</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {fields.map((f) => {
            const conflict = f.comparison === "conflict";
            return (
              <tr key={f.field} className={`align-top ${conflict ? "bg-rose-50/60" : ""}`}>
                <th
                  scope="row"
                  className={`whitespace-nowrap px-3 py-2 text-left font-medium text-slate-700 ${
                    conflict ? "border-l-4 border-rose-500" : "border-l-4 border-transparent"
                  }`}
                >
                  {f.label}
                  <div className="mt-1">
                    <ComparisonBadge comparison={f.comparison} severity={f.severity} />
                  </div>
                </th>
                <td className="px-3 py-2 text-slate-700">
                  <Value value={formatValue(f.crm_value, timeZone)} original={f.crm_original} />
                </td>
                <td className="px-3 py-2 text-slate-700">
                  <Value value={formatValue(f.calendar_value, timeZone)} original={f.calendar_original} />
                </td>
                <td className="min-w-[14rem] px-3 py-2">
                  <p className="font-medium text-slate-900">{formatValue(f.value, timeZone)}</p>
                  {f.selected_source && (
                    <p className="text-xs text-indigo-700">from {SOURCE_LABEL[f.selected_source]}</p>
                  )}
                  <p className="mt-1 text-xs text-slate-500">{f.reason}</p>
                  {f.normalization_notes.map((note) => (
                    <p key={note} className="mt-1 text-xs text-amber-700">
                      {note}
                    </p>
                  ))}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// Shows the normalized value and, when it differs, the original text exactly as the source sent it.
function Value({ value, original }: { value: string; original: FieldProvenance["crm_original"] }) {
  const raw = original === null || original === undefined ? null : Array.isArray(original) ? original.join(", ") : String(original);
  return (
    <div className="max-w-[16rem] break-words">
      <p>{value}</p>
      {raw !== null && raw !== value && <p className="mt-0.5 font-mono text-[11px] text-slate-400">raw: {raw}</p>}
    </div>
  );
}
