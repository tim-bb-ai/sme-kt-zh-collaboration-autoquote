import type { FunctionComponent, ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { AdminSection } from "@/components/admin/admin-section";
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
        <AdminSection
            id="document-index-title"
            title={t("admin.documents.title")}
            text={
                <>
                    {t("admin.documents.description")}
                    <span className="mt-1 block text-xs leading-4">
                        {meta} · {t("admin.documents.index.pending", { count: indexStatus.pending_file_count })}
                    </span>
                </>
            }
            actions={actions}
        >
            {runningIndexing !== null && (
                <div className="flex flex-col gap-2">
                    <Progress value={getIndexingPercentage(runningIndexing)} aria-label={t("admin.documents.index.progressLabel")} />
                    <span className="text-sm text-muted-foreground">
                        {t("admin.documents.index.progress", { processedCount: runningIndexing.processed_file_count, totalCount: runningIndexing.total_file_count })}
                    </span>
                </div>
            )}
            <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                {stats.map((stat) => (
                    <div key={stat.key} className="flex flex-col gap-1 rounded-md bg-surface p-4">
                        <dt className="text-xs leading-4 text-muted-foreground">{stat.label}</dt>
                        <dd className="font-heading text-2xl leading-8 font-bold text-ink">{stat.count}</dd>
                    </div>
                ))}
            </dl>
        </AdminSection>
    );
};
