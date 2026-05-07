import { DatasetCard } from "@/components/dataset/DatasetCard"
import type { Dataset } from "@/lib/types"

interface NumberedDatasetItemProps {
  dataset: Dataset
  index: number
}

export function NumberedDatasetItem({
  dataset,
  index,
}: NumberedDatasetItemProps) {
  return (
    <li className="flex items-start gap-4 sm:gap-6">
      <span
        className="text-tertiary text-h2 shrink-0 select-none font-mono tabular-nums leading-none"
        aria-hidden="true"
      >
        {String(index + 1).padStart(2, "0")}
      </span>
      <div className="min-w-0 flex-1">
        <DatasetCard dataset={dataset} />
      </div>
    </li>
  )
}
