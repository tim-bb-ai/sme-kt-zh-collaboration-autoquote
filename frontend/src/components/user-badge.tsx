import type { FunctionComponent } from "react";
import { Link } from "@tanstack/react-router";
import { UserIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { useUserProfile } from "@/hooks/useUserProfile";

// Who uses the tool, always in sight in the top bar; a click leads to the field in the admin. Marked while nobody is set.
export const UserBadge: FunctionComponent = () => {
    const { t } = useTranslation();
    const profile = useUserProfile();

    if (profile === null) {
        return null;
    }
    const isSet = profile.name !== "";
    return (
        <Link
            to="/admin"
            title={isSet ? t("header.userHint") : t("header.userMissingHint")}
            className={cn(
                "mr-2 inline-flex min-h-10 items-center gap-2 rounded-md border px-3 text-sm transition-colors hover:bg-surface",
                isSet ? "border-border font-semibold text-ink" : "border-bb-gelb bg-bb-gelb-50 text-ink",
            )}
        >
            <UserIcon aria-hidden="true" className="size-4 shrink-0" />
            {isSet ? profile.name : t("header.userMissing")}
        </Link>
    );
};
