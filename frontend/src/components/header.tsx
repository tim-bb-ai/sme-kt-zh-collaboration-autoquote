import type { FunctionComponent } from "react";
import { Link } from "@tanstack/react-router";
import { FileTextIcon, SlidersHorizontalIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { ApiCostBadge } from "@/components/offer/api-cost-badge";
import { UserBadge } from "@/components/user-badge";
import { APP_CONFIG } from "@/config";
import { useOpenRun } from "@/hooks/useOpenRun";

const NAV_LINK_CLASS_NAME =
    "inline-flex h-10 items-center gap-2 rounded-md px-4 text-sm font-semibold text-bb-grau-dunkel transition-colors hover:bg-surface hover:text-ink data-[status=active]:bg-ink data-[status=active]:text-white [&_svg]:size-4";

export const Header: FunctionComponent = () => {
    const { t } = useTranslation();
    const openRun = useOpenRun();

    return (
        <header className="border-b border-border bg-white">
            <div className="page-container flex min-h-18 flex-wrap items-center gap-x-6 gap-y-2 py-2">
                <Link to="/offerte" className="flex items-center gap-4 rounded-md focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-ink">
                    <img src={APP_CONFIG.logo} alt={APP_CONFIG.logoAlt} style={{ height: APP_CONFIG.logoHeaderHeightPx }} className="w-auto max-w-full" />
                    <span aria-hidden="true" className="h-9 w-px bg-border" />
                    <span className="flex flex-col leading-tight">
                        <span className="flex items-center gap-2">
                            <span className="font-heading text-lg font-bold text-ink">{t("header.product")}</span>
                            <span
                                title={t("header.versionDate", { date: APP_CONFIG.versionDate })}
                                className="rounded-full bg-ink px-2 py-0.5 text-xs font-semibold whitespace-nowrap text-white"
                            >
                                {t("header.version", { version: APP_CONFIG.version })}
                            </span>
                        </span>
                        <span className="text-xs text-muted-foreground">{t("header.tagline")}</span>
                    </span>
                </Link>
                <nav aria-label={t("header.mainNavigation")} className="ml-auto flex flex-wrap items-center gap-1.5">
                    {openRun !== null && <ApiCostBadge extractionId={openRun.extractionId} isBusy={openRun.isBusy} />}
                    <UserBadge />
                    <Link to="/offerte" className={NAV_LINK_CLASS_NAME}>
                        <FileTextIcon aria-hidden="true" />
                        {t("navigation.offer")}
                    </Link>
                    <Link to="/admin" className={NAV_LINK_CLASS_NAME}>
                        <SlidersHorizontalIcon aria-hidden="true" />
                        {t("navigation.admin")}
                    </Link>
                </nav>
            </div>
        </header>
    );
};
