import { useSyncExternalStore } from "react";
import { userProfileService } from "@/services/user-profile";
import type { UserProfile } from "@/services/user-profile";

// Who uses the tool in this browser (Tim, 15.12.2026), shared by the top bar, the admin and the offer view. null until it is loaded.
let profile: UserProfile | null = null;
let isRequested = false;
const listeners = new Set<() => void>();

const publish = (next: UserProfile) => {
    profile = next;
    listeners.forEach((listener) => listener());
};

const subscribe = (listener: () => void) => {
    listeners.add(listener);
    if (!isRequested) {
        isRequested = true;
        userProfileService
            .getProfile()
            .then(publish)
            .catch(() => {
                isRequested = false;
            });
    }
    return () => listeners.delete(listener);
};

export const useUserProfile = (): UserProfile | null => useSyncExternalStore(subscribe, () => profile);

// The person set may have been changed or removed in the admin.
export const reloadUserProfile = async (): Promise<void> => publish(await userProfileService.getProfile());

export const setUserName = async (name: string): Promise<void> => publish(await userProfileService.setName(name));
