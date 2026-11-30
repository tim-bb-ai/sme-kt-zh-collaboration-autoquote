import type { FunctionComponent } from "react";
import { Link } from "@tanstack/react-router";
import { CalculatorIcon, ListChecksIcon, MailIcon, PackageIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/utils";

const MODULE_LINK_CLASS_NAME =
    "group flex items-center gap-3 rounded-md p-2.5 text-ink transition-colors hover:bg-surface data-[status=active]:bg-surface data-[status=active]:shadow-[inset_3px_0_0_var(--color-ink)]";

// The settings of the tool, each with its bb colour.
const ADMIN_MODULES = [
    { to: "/admin/artikel", icon: PackageIcon, labelKey: "articles", tileClassName: "bg-bb-blau" },
    { to: "/admin/offertregeln", icon: CalculatorIcon, labelKey: "quoteRules", tileClassName: "bg-bb-gruen" },
    { to: "/admin/antwortmail", icon: MailIcon, labelKey: "replyMail", tileClassName: "bg-bb-gelb" },
    { to: "/admin/mailangaben", icon: ListChecksIcon, labelKey: "mailDetails", tileClassName: "bg-bb-lachs" },
] as const;

export const AdminModulesNav: FunctionComponent = () => {
    const { t } = useTranslation();

    return (
        <aside className="flex w-full flex-col gap-3 rounded-lg border border-border bg-card p-3 lg:sticky lg:top-6 lg:w-72 lg:shrink-0">
            <span className="px-2.5 pt-1.5 text-xs font-semibold tracking-[0.05em] text-muted-foreground uppercase">{t("admin.modules.title")}</span>
            <nav aria-label={t("admin.modules.title")} className="flex flex-col gap-1">
                {ADMIN_MODULES.map((adminModule) => (
                    <Link key={adminModule.to} to={adminModule.to} className={MODULE_LINK_CLASS_NAME}>
                        <span aria-hidden="true" className={cn("flex size-9 shrink-0 items-center justify-center rounded-md text-ink", adminModule.tileClassName)}>
                            <adminModule.icon className="size-[1.15rem]" />
                        </span>
                        <span className="flex min-w-0 flex-col">
                            <span className="text-sm font-semibold">{t(`admin.modules.${adminModule.labelKey}`)}</span>
                            <span className="truncate text-xs text-muted-foreground">{t(`admin.modules.${adminModule.labelKey}Hint`)}</span>
                        </span>
                    </Link>
                ))}
            </nav>
        </aside>
    );
};
