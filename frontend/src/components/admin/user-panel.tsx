import { useCallback, useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { UserIcon, UserPlusIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "cn";
import { StaffDialog } from "@/components/admin/staff-dialog";
import { ComboField } from "@/components/offer/fields";
import { Button } from "@/components/ui/button";
import { reloadUserProfile, setUserName, useUserProfile } from "@/hooks/useUserProfile";
import { quoteDraftService } from "@/services/quote-draft";

// Who uses the tool in this browser (Tim, 15.12.2026), picked from the staff list by name or short sign. New quotes start with this
// person as VK and with the ABW and the graphic designer assigned to them.
export const UserPanel: FunctionComponent = () => {
    const { t } = useTranslation();
    const profile = useUserProfile();
    const [people, setPeople] = useState<string[]>([]);
    const [aliases, setAliases] = useState<Record<string, string>>({});
    const [error, setError] = useState<string | null>(null);
    const [isAdding, setIsAdding] = useState(false);

    const loadPeople = useCallback(() => {
        quoteDraftService
            .getHeaderOptions()
            .then((options) => {
                setPeople(options.people);
                setAliases(Object.fromEntries(Object.entries(options.staff_codes).map(([code, name]) => [name, code])));
            })
            .catch(() => setPeople([]));
    }, []);
    useEffect(loadPeople, [loadPeople]);
    const handleStaffChanged = () => {
        loadPeople();
        reloadUserProfile().catch(() => undefined);
    };

    const save = async (name: string) => {
        setError(null);
        try {
            await setUserName(name);
        } catch (caught: unknown) {
            setError(t("admin.user.error", { detail: caught instanceof Error ? caught.message : String(caught) }));
        }
    };
    const isSet = profile !== null && profile.name !== "";

    return (
        <section
            aria-label={t("admin.user.title")}
            className={cn("flex flex-col gap-2.5 rounded-md border p-2.5", profile !== null && !isSet ? "border-bb-gelb bg-bb-gelb-50" : "border-border")}
        >
            <span className="flex items-center gap-3">
                <span aria-hidden="true" className="flex size-9 shrink-0 items-center justify-center rounded-md bg-bb-blau text-ink">
                    <UserIcon className="size-[1.15rem]" />
                </span>
                <span className="text-sm leading-5 font-semibold">{t("admin.user.title")}</span>
            </span>
            <ComboField
                label={t("admin.user.name")}
                value={profile?.name ?? ""}
                options={people}
                aliases={aliases}
                onlyOptions={people.length > 0}
                onCommit={(name) => void save(name)}
                chooseLabel={t("admin.user.choose")}
            />
            {isSet ? (
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs leading-4">
                    <dt className="text-muted-foreground">{t("admin.user.handler")}</dt>
                    <dd className="break-words">{profile.handler || t("admin.user.handlerMissing")}</dd>
                    <dt className="text-muted-foreground">{t("admin.user.designer")}</dt>
                    <dd className="break-words">{profile.designer || t("admin.user.designerMissing")}</dd>
                </dl>
            ) : null}
            <span className="text-xs leading-4 break-words text-muted-foreground">{t("admin.user.hint")}</span>
            <Button variant="outline" size="sm" className="h-auto min-h-9 w-full whitespace-normal" onClick={() => setIsAdding(true)}>
                <UserPlusIcon />
                {t("admin.user.add")}
            </Button>
            {isAdding && <StaffDialog onChanged={handleStaffChanged} onClose={() => setIsAdding(false)} />}
            {error !== null && <span className="text-xs break-words text-destructive">{error}</span>}
        </section>
    );
};
