import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Progress } from "@/components/ui/progress";
import { getIndexingPercentage } from "@/lib/document-index";
import { DocumentCategories, IndexingStates } from "@/services/document-index";
import type { DocumentIndexStatus } from "@/services/document-index";

interface Props {
    indexStatus: DocumentIndexStatus;
    meta: string;
    actions: ReactNode;
}

export const DocumentIndexPanel: FunctionComponent<Props> = (props: Props) => {
    const { indexStatus, meta, actions } = props;
    const { t } = useTranslation();

    const runningIndexing = indexStatus.indexing?.state === IndexingStates.RUNNING ? indexStatus.indexing : null;
    const stats = [
        ...Object.values(DocumentCategories).map((category) => ({
            key: category,
            label: t(`admin.documents.categories.${category}`),
            count: indexStatus.document_counts[category],
        })),
    ];

    return (
        <section aria-labelledby="document-index-title" className="flex flex-col gap-4 rounded-lg border border-border bg-card p-6">
            <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="flex max-w-2xl flex-col gap-1">
                    <h2 id="document-index-title" className="text-xl font-bold">
                        {t("admin.documents.title")}
                    </h2>
                    <p className="text-sm text-muted-foreground">{t("admin.documents.description")}</p>
                    <span className="text-xs text-muted-foreground">
                        {meta} · {t("admin.documents.index.pending", { count: indexStatus.pending_file_count })}
                    </span>
                </div>
                <div className="flex flex-wrap items-center gap-2">{actions}</div>
            </div>
            {runningIndexing !== null && (
                <div className="flex flex-col gap-2">
                    <Progress value={getIndexingPercentage(runningIndexing)} aria-label={t("admin.documents.index.progressLabel")} />
                    <span className="text-sm text-muted-foreground">
                        {t("admin.documents.index.progress", { processedCount: runningIndexing.processed_file_count, totalCount: runningIndexing.total_file_count })}
                    </span>
                </div>
            )}
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {stats.map((stat) => (
                    <div key={stat.key} className="flex flex-col gap-1 rounded-lg bg-surface p-4">
                        <dt className="text-xs font-semibold tracking-[0.05em] text-muted-foreground uppercase">{stat.label}</dt>
                        <dd className="font-heading text-2xl font-bold text-ink">{stat.count}</dd>
                    </div>
                ))}
            </dl>
        </section>
    );
};
