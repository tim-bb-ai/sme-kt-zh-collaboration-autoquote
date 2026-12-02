import { ApiClient } from "@/services/api";

// The exchange rates bb's CFO sets: CHF per unit of the currency. They price the purchase prices of the shop,
// the price lists and the supplier articles (Kurs in the P-Konfig).
export interface ExchangeRates {
    // Purchase rates (EK).
    rates: Record<string, number>;
    // Rates for a quote to the customer in that currency (PDF); missing: the purchase rate applies.
    quote_rates: Record<string, number>;
}

class ExchangeRatesService extends ApiClient {
    getRates(): Promise<ExchangeRates> {
        return this.get<ExchangeRates>("/exchange-rates");
    }

    setRates(rates: ExchangeRates): Promise<ExchangeRates> {
        return this.put<ExchangeRates>("/exchange-rates", rates);
    }
}

export const exchangeRatesService = new ExchangeRatesService();
