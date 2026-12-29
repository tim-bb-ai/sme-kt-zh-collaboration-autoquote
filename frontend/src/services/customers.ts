import { ApiClient } from "@/services/api";

// A customer of bb's customer list (local only, in the backend's data/kunden folder).
export interface Customer {
    number: string;
    company: string;
    company_2: string;
    street: string;
    postal_code: string;
    city: string;
    phone: string;
    mobile: string;
    email: string;
    payment_terms: string;
    // VK as a name, ABW (Sachbearbeiter) as enventa's short sign.
    sales_rep: string;
    handler: string;
    search_name: string;
    country: string;
    // Language of the customer's documents (de, en, fr, it); empty when the list does not say.
    language: string;
    // Currency of the customer (CHF, EUR, USD, GBP); empty when the list does not say.
    currency: string;
    status: string;
    // Set when the status is one the salesperson has to know about before the quote goes out.
    status_note: string;
}

class CustomersService extends ApiClient {
    search(query: string): Promise<Customer[]> {
        return this.get<Customer[]>(`/customers?query=${encodeURIComponent(query)}`);
    }

    find(number: string): Promise<Customer> {
        return this.get<Customer>(`/customers/${encodeURIComponent(number)}`);
    }
}

export const customersService = new CustomersService();
