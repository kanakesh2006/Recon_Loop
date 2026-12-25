import { describeTxn } from "../format";

/** The rows behind an item, named by the file they came from. */
export default function TxnList({ ids }: { ids: string[] }) {
  return (
    <ul className="space-y-0.5 text-xs text-muted">
      {ids.map((txnId) => {
        const { source, id } = describeTxn(txnId);
        return (
          <li key={txnId}>
            {source} <span className="font-mono break-all">{id}</span>
          </li>
        );
      })}
    </ul>
  );
}
