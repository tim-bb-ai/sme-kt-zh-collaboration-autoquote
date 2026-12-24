import type { FunctionComponent } from "react";
import { Link } from "@tanstack/react-router";
import { UserIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { useUserProfile } from "@/hooks/useUserProfile";

// Who uses the tool, always in sight in the top bar; a click leads to the field in the admin. Marked while nobody is set.
const initialsOf = (name: string): string => {
    const words = name.split(/\s+/).filter((word) => word !== "");
    return [words[0], words.length > 1 ? words.at(-1) : undefined].map((word) => word?.charAt(0).toUpperCase() ?? "").join("");
};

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
                "ml-2 inline-flex min-h-10 items-center gap-2.5 rounded-md text-sm transition-colors",
                isSet ? "pl-2 font-medium text-bb-grau-dunkel hover:text-ink" : "border border-bb-gelb bg-bb-gelb-50 px-3 text-ink hover:bg-bb-gelb-25",
            )}
        >
            {isSet ? (
                <>
                    {profile.name}
                    <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-bb-blau-25 text-xs font-bold text-ink">
                        {initialsOf(profile.name)}
                    </span>
                </>
            ) : (
                <>
                    <UserIcon aria-hidden="true" className="size-4 shrink-0" />
                    {t("header.userMissing")}
                </>
            )}
        </Link>
    );
};
