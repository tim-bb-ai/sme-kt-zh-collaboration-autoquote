import { useEffect, useState } from "react";
import type { FunctionComponent } from "react";
import { XIcon } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { staffService } from "@/services/staff";
import type { AddedStaffMember, StaffMember, StaffOverview } from "@/services/staff";

interface Props {
    // The list of people changed.
    onChanged: () => void;
    onClose: () => void;
}

const EMPTY_PERSON: StaffMember = { name: "", code: "", area: "", function: "", phone: "", email: "" };
const TEXT_FIELDS = ["name", "code", "function", "phone", "email"] as const;
const REQUIRED_FIELDS: (keyof StaffMember)[] = ["name", "code", "area"];

// Adds people who are not in the staff list yet (Tim, 15.12.2026), and changes or deletes those added here.
export const StaffDialog: FunctionComponent<Props> = ({ onChanged, onClose }) => {
    const { t } = useTranslation();
    const [overview, setOverview] = useState<StaffOverview>({ added: [], areas: [] });
    const [person, setPerson] = useState<StaffMember>(EMPTY_PERSON);
    // The added person being changed; null while a new one is typed in.
    const [editedId, setEditedId] = useState<string | null>(null);
    // The person whose deletion waits for a second click.
    const [deletingId, setDeletingId] = useState<string | null>(null);
    const [isSaving, setIsSaving] = useState(false);
    const [message, setMessage] = useState<{ isError: boolean; text: string } | null>(null);

    const showError = (caught: unknown) => setMessage({ isError: true, text: caught instanceof Error ? caught.message : String(caught) });

    useEffect(() => {
        staffService.getStaff().then(setOverview).catch(showError);
    }, []);

    const startNew = () => {
        setEditedId(null);
        setPerson(EMPTY_PERSON);
    };
    const edit = (member: AddedStaffMember) => {
        const { id, ...values } = member;
        setEditedId(id);
        setPerson(values);
        setDeletingId(null);
        setMessage(null);
    };
    const run = async (request: Promise<StaffOverview>, done: string) => {
        setIsSaving(true);
        setMessage(null);
        try {
            setOverview(await request);
            startNew();
            setMessage({ isError: false, text: done });
            onChanged();
        } catch (caught: unknown) {
            showError(caught);
        } finally {
            setIsSaving(false);
            setDeletingId(null);
        }
    };
    const save = () => run(editedId === null ? staffService.addMember(person) : staffService.updateMember(editedId, person), t("admin.staff.saved", { name: person.name.trim() }));
    const remove = (member: AddedStaffMember) => run(staffService.deleteMember(member.id), t("admin.staff.deleted", { name: member.name }));
    const isComplete = REQUIRED_FIELDS.every((key) => person[key].trim() !== "");

    return (
        <Dialog open onOpenChange={(isOpen) => !isOpen && onClose()}>
            <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-[640px]">
                <div className="flex items-start justify-between gap-3">
                    <div className="flex min-w-0 flex-col gap-0.5">
                        <DialogTitle>{editedId === null ? t("admin.staff.title") : t("admin.staff.editTitle")}</DialogTitle>
                        <DialogDescription>{t("admin.staff.description")}</DialogDescription>
                    </div>
                    <DialogClose asChild>
                        <Button variant="ghost" size="icon" className="-mt-1 -mr-2" aria-label={t("common.close")}>
                            <XIcon />
                        </Button>
                    </DialogClose>
                </div>
                <form
                    className="flex flex-col gap-4"
                    onSubmit={(event) => {
                        event.preventDefault();
                        void save();
                    }}
                >
                    <div className="grid gap-4 sm:grid-cols-2">
                        {TEXT_FIELDS.map((key) => (
                            <div key={key} className="flex min-w-0 flex-col gap-2">
                                <Label htmlFor={`staff-${key}`}>
                                    {t(`admin.staff.fields.${key}`)}
                                    {REQUIRED_FIELDS.includes(key) && " *"}
                                </Label>
                                <Input
                                    id={`staff-${key}`}
                                    type={key === "email" ? "email" : key === "phone" ? "tel" : "text"}
                                    autoComplete="off"
                                    value={person[key]}
                                    onChange={(event) => setPerson({ ...person, [key]: event.target.value })}
                                />
                            </div>
                        ))}
                        <div className="flex min-w-0 flex-col gap-2">
                            <Label htmlFor="staff-area">{t("admin.staff.fields.area")} *</Label>
                            <Select value={person.area} onValueChange={(area) => setPerson({ ...person, area })}>
                                <SelectTrigger id="staff-area" className="w-full">
                                    <SelectValue placeholder={t("admin.staff.chooseArea")} />
                                </SelectTrigger>
                                <SelectContent>
                                    {overview.areas.map((area) => (
                                        <SelectItem key={area} value={area}>
                                            {area}
                                        </SelectItem>
                                    ))}
                                </SelectContent>
                            </Select>
                        </div>
                    </div>
                    <p className="text-xs leading-4 text-muted-foreground">{t("admin.staff.areaHint")}</p>
                    {message !== null && (
                        <p role={message.isError ? "alert" : "status"} className={message.isError ? "text-sm text-destructive" : "text-sm"}>
                            {message.text}
                        </p>
                    )}
                    <div className="flex flex-row-reverse flex-wrap items-center gap-2 border-t border-border pt-4">
                        <Button type="submit" disabled={isSaving || !isComplete}>
                            {editedId === null ? t("admin.staff.add") : t("admin.staff.save")}
                        </Button>
                        {editedId !== null && (
                            <Button type="button" variant="text" onClick={startNew}>
                                {t("common.cancel")}
                            </Button>
                        )}
                    </div>
                </form>
                {overview.added.length > 0 && (
                    <section aria-labelledby="staff-added" className="flex flex-col gap-2 border-t border-border pt-4">
                        <h3 id="staff-added" className="text-sm font-semibold">
                            {t("admin.staff.added")}
                        </h3>
                        <ul className="flex flex-col divide-y divide-border">
                            {overview.added.map((member) => (
                                <li key={member.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                                    <span className="min-w-0 break-words">
                                        <span className="font-semibold">{member.name}</span> {member.code} · {member.area}
                                    </span>
                                    <span className="flex gap-3">
                                        <Button type="button" variant="text" disabled={isSaving} onClick={() => edit(member)}>
                                            {t("admin.staff.edit")}
                                        </Button>
                                        <Button
                                            type="button"
                                            variant="text"
                                            disabled={isSaving}
                                            onClick={() => (deletingId === member.id ? void remove(member) : setDeletingId(member.id))}
                                        >
                                            {deletingId === member.id ? t("admin.staff.confirmDelete") : t("admin.staff.delete")}
                                        </Button>
                                    </span>
                                </li>
                            ))}
                        </ul>
                    </section>
                )}
            </DialogContent>
        </Dialog>
    );
};
