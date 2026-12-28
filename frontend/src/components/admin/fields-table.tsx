import type { FunctionComponent } from "react";
import { DownloadIcon, PlusIcon, UploadIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { AdminSection } from "@/components/admin/admin-section";
import { FileFormatMenuButton } from "@/components/admin/file-format-menu-button";
import { Button } from "@/components/ui/button";
import { useExtractionConfiguration } from "@/hooks/useExtractionConfiguration";
import { cn } from "@/lib/utils";
import type { ConfigurationFileFormat, ExtractionField } from "@/services/extraction-configuration";

const COLUMNS_CLASS_NAME = "grid grid-cols-[minmax(170px,2fr)_92px_56px_minmax(220px,4fr)] gap-x-4";

interface Props {
    fields: ExtractionField[];
    onImport: (fileFormat: ConfigurationFileFormat) => void;
    onSelectField: (key: ExtractionField["key"]) => void;
    onAddField: () => void;
}

export const FieldsTable: FunctionComponent<Props> = (props: Props) => {
    const { fields, onImport, onSelectField, onAddField } = props;
    const { t } = useTranslation();
    const { isSaving, exportConfiguration } = useExtractionConfiguration();

    return (
        <AdminSection
            id="fields-title"
            title={t("admin.fields.title")}
            text={t("admin.fields.hint")}
            actions={
                <>
                    <FileFormatMenuButton
                        label={t("admin.details.import")}
                        menuLabel={t("admin.details.chooseImportFormat")}
                        icon={<UploadIcon />}
                        isDisabled={isSaving}
                        onSelect={onImport}
                    />
                    <FileFormatMenuButton
                        label={t("admin.details.export")}
                        menuLabel={t("admin.details.chooseExportFormat")}
                        icon={<DownloadIcon />}
                        isDisabled={isSaving}
                        onSelect={(fileFormat) => void exportConfiguration(fileFormat)}
                    />
                    <Button variant="outline" size="sm" onClick={onAddField}>
                        <PlusIcon />
                        {t("admin.fields.add")}
                    </Button>
                </>
            }
        >
            <div className="overflow-x-auto">
                <div className="min-w-[600px]">
                    <div aria-hidden="true" className={cn(COLUMNS_CLASS_NAME, "pb-2 text-xs leading-4 text-muted-foreground")}>
                        <span>{t("admin.fields.columns.field")}</span>
                        <span>{t("admin.fields.columns.type")}</span>
                        <span>{t("admin.fields.columns.required")}</span>
                        <span>{t("admin.fields.columns.description")}</span>
                    </div>
                    {fields.map((field) => (
                        <button
                            key={field.key}
                            type="button"
                            onClick={() => onSelectField(field.key)}
                            className={cn(
                                COLUMNS_CLASS_NAME,
                                "w-full cursor-pointer items-start border-t border-border py-3 text-left leading-5 hover:bg-bb-blau-25/60 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary",
                            )}
                        >
                            <span className="flex min-w-0 flex-col">
                                <span className="text-sm font-semibold break-words">{field.label}</span>
                                <code className="text-xs leading-4 break-all text-muted-foreground">{field.key}</code>
                            </span>
                            <span className="text-sm">{t(`admin.fieldTypes.${field.type}`)}</span>
                            <span className="text-sm">{field.is_required ? t("common.yes") : t("common.no")}</span>
                            <span className="min-w-0 text-sm break-words text-muted-foreground">{field.description}</span>
                        </button>
                    ))}
                </div>
            </div>
        </AdminSection>
    );
};
