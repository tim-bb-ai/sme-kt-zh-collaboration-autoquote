import { ApiClient } from "@/services/api";

// A person as the staff list has them; phone, e-mail and function stand on the quote of a VK.
export interface StaffMember {
    code: string;
    name: string;
    area: string;
    function: string;
    phone: string;
    email: string;
}

export interface AddedStaffMember extends StaffMember {
    id: string;
}

// The people added in the admin, and the areas to choose from.
export interface StaffOverview {
    added: AddedStaffMember[];
    areas: string[];
}

class StaffService extends ApiClient {
    getStaff(): Promise<StaffOverview> {
        return this.get<StaffOverview>("/staff");
    }

    addMember(person: StaffMember): Promise<StaffOverview> {
        return this.post<StaffOverview>("/staff", person);
    }

    updateMember(id: string, person: StaffMember): Promise<StaffOverview> {
        return this.put<StaffOverview>(`/staff/${id}`, person);
    }

    deleteMember(id: string): Promise<StaffOverview> {
        return this.delete<StaffOverview>(`/staff/${id}`);
    }
}

export const staffService = new StaffService();
