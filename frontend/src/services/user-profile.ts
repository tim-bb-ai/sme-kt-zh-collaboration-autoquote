import { ApiClient } from "@/services/api";

// The person who uses the tool in this browser; their new quotes start with them as VK.
export interface UserProfile {
    // Empty while nobody is set.
    name: string;
    // The ABW and the graphic designer who work with the person; handler is empty while no ABW is assigned.
    handler: string;
    designer: string;
}

class UserProfileService extends ApiClient {
    getProfile(): Promise<UserProfile> {
        return this.get<UserProfile>("/user-profile");
    }

    setName(name: string): Promise<UserProfile> {
        return this.put<UserProfile>("/user-profile", { name });
    }
}

export const userProfileService = new UserProfileService();
