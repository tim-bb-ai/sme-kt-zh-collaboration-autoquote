import { useState } from "react";
import type { FunctionComponent } from "react";
import { Link } from "@tanstack/react-router";
import { CalculatorIcon, CoinsIcon, FilesIcon, ListChecksIcon, MailIcon, PackageIcon, PresentationIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { tileColour } from "@/components/admin/tile-colours";
import { UserPanel } from "@/components/admin/user-panel";
import { Switch } from "@/components/ui/switch";
import { setDemoMode, useDemoMode } from "@/hooks/useDemoMode";
import { cn } from "@/lib/utils";

const MODULE_LINK_CLASS_NAME =
    "group flex items-center gap-3 rounded-md border border-transparent p-2.5 text-ink transition-colors hover:bg-surface data-[status=active]:border-ink data-[status=active]:bg-surface";

// The settings of the tool.
const ADMIN_MODULES = [
    { to: "/admin/artikel", icon: PackageIcon, labelKey: "articles" },
    { to: "/admin/offertregeln", icon: CalculatorIcon, labelKey: "quoteRules" },
    { to: "/admin/antwortmail", icon: MailIcon, labelKey: "replyMail" },
    { to: "/admin/mailangaben", icon: ListChecksIcon, labelKey: "mailDetails" },
    { to: "/admin/dokumente", icon: FilesIcon, labelKey: "documentSlots" },
    { to: "/admin/kosten", icon: CoinsIcon, labelKey: "apiCosts" },
] as const;
// The colours run through the whole column: the user panel on top, the settings, then the demo mode.
const FIRST_MODULE_TILE = 1;

export const AdminModulesNav: FunctionComponent = () => {
    const { t } = useTranslation();

    return (
        <aside className="flex w-full flex-col gap-3 rounded-xl border border-border bg-card p-3 shadow-panel lg:sticky lg:top-6 lg:w-72 lg:shrink-0">
            <UserPanel />
            <span className="px-[11px] pt-1.5 text-[0.9375rem] leading-6 font-bold">{t("admin.modules.title")}</span>
            <nav aria-label={t("admin.modules.title")} className="flex flex-col gap-1">
                {ADMIN_MODULES.map((adminModule, index) => (
                    <Link key={adminModule.to} to={adminModule.to} className={MODULE_LINK_CLASS_NAME}>
                        <span aria-hidden="true" className={cn("flex size-9 shrink-0 items-center justify-center rounded-md text-ink", tileColour(FIRST_MODULE_TILE + index))}>
                            <adminModule.icon className="size-[1.15rem]" />
                        </span>
                        <span className="flex min-w-0 flex-col gap-0.5">
                            <span className="text-sm leading-5 font-semibold">{t(`admin.modules.${adminModule.labelKey}`)}</span>
                            <span className="text-xs leading-4 break-words text-muted-foreground">{t(`admin.modules.${adminModule.labelKey}Hint`)}</span>
                        </span>
                    </Link>
                ))}
            </nav>
            <DemoModeSwitch />
        </aside>
    );
};

// Vorzeigemodus (Tim, 03.12.2026): one switch for the whole tool; on, every margin shows a made-up 20 to 25 % (workshops).
const DemoModeSwitch: FunctionComponent = () => {
    const { t } = useTranslation();
    const isOn = useDemoMode();
    const [isSaving, setIsSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const toggle = async (checked: boolean) => {
        setIsSaving(true);
        setError(null);
        try {
            await setDemoMode(checked);
        } catch (caught: unknown) {
            setError(t("admin.modules.demoModeError", { detail: caught instanceof Error ? caught.message : String(caught) }));
        } finally {
            setIsSaving(false);
        }
    };

    return (
        <label className={cn("flex flex-col gap-2 rounded-md border border-border p-2.5", isOn && "border-ink bg-bb-gelb-50")}>
            <span className="flex items-center gap-3">
                <span
                    aria-hidden="true"
                    className={cn("flex size-9 shrink-0 items-center justify-center rounded-md text-ink", tileColour(FIRST_MODULE_TILE + ADMIN_MODULES.length))}
                >
                    <PresentationIcon className="size-[1.15rem]" />
                </span>
                <span className="min-w-0 flex-1 text-sm leading-5 font-semibold">{t("admin.modules.demoMode")}</span>
                <Switch checked={isOn} disabled={isSaving} onCheckedChange={(checked) => void toggle(checked)} />
            </span>
            <span className="text-xs leading-4 break-words text-muted-foreground">{isOn ? t("admin.modules.demoModeOn") : t("admin.modules.demoModeHint")}</span>
            {error !== null && <span className="text-xs leading-4 break-words text-destructive">{error}</span>}
        </label>
    );
};
