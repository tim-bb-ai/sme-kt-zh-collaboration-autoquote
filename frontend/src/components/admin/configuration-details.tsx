import { useState } from "react";
import type { FunctionComponent } from "react";
import { ScanEyeIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useExtractionConfiguration } from "@/hooks/useExtractionConfiguration";
import { formatDay } from "@/lib/dates";
import { cn } from "@/lib/utils";
import type { ExtractionConfiguration } from "@/services/extraction-configuration";

// Name and description look like the title of the other pages and are changed in place; the text keeps the left edge of the page.
const INLINE_EDIT_CLASS_NAME = "-ml-[11px] min-h-0 w-[calc(100%+11px)] resize-none border-transparent bg-transparent px-2.5";

interface Props {
    extractionConfiguration: ExtractionConfiguration;
    onPreview: () => void;
}

export const ConfigurationDetails: FunctionComponent<Props> = (props: Props) => {
    const { extractionConfiguration, onPreview } = props;
    const { t } = useTranslation();
    const { updateDetails } = useExtractionConfiguration();
    const [name, setName] = useState(extractionConfiguration.name);
    const [description, setDescription] = useState(extractionConfiguration.description);

    const requiredCount = extractionConfiguration.fields.filter((field) => field.is_required).length;

    const handleDetailsBlur = () => {
        const trimmedName = name.trim();
        const trimmedDescription = description.trim();
        if (trimmedName === "") {
            setName(extractionConfiguration.name);
            return;
        }
        setName(trimmedName);
        setDescription(trimmedDescription);
        const hasChanged = trimmedName !== extractionConfiguration.name || trimmedDescription !== extractionConfiguration.description;
        if (hasChanged) {
            void updateDetails(trimmedName, trimmedDescription);
        }
    };

    return (
        <div className="flex flex-col gap-0.5">
            <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
                <div className="min-w-0 flex-[1_1_24rem]">
                    <label htmlFor="configuration-name" className="sr-only">
                        {t("admin.details.nameLabel")}
                    </label>
                    <Textarea
                        id="configuration-name"
                        rows={1}
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        onBlur={handleDetailsBlur}
                        className={cn(INLINE_EDIT_CLASS_NAME, "py-0 font-heading text-[1.75rem] leading-10 font-bold tracking-[-0.02em] text-ink")}
                    />
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <Button variant="outline" onClick={onPreview}>
                        <ScanEyeIcon />
                        {t("admin.details.preview")}
                    </Button>
                </div>
            </div>
            <label htmlFor="configuration-description" className="sr-only">
                {t("admin.details.descriptionLabel")}
            </label>
            <Textarea
                id="configuration-description"
                rows={1}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                onBlur={handleDetailsBlur}
                placeholder={t("admin.details.descriptionPlaceholder")}
                className={cn(INLINE_EDIT_CLASS_NAME, "max-w-3xl py-1 text-muted-foreground focus-visible:text-foreground")}
            />
            <div className="flex flex-wrap items-center gap-x-3 text-xs leading-4 text-muted-foreground">
                <span>{t("admin.details.lastEdited", { date: formatDay(extractionConfiguration.update_timestamp) })}</span>
                <span>{t("admin.details.summary", { count: extractionConfiguration.fields.length, requiredCount })}</span>
            </div>
        </div>
    );
};
