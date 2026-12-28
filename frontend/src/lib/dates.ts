const pad = (value: number): string => String(value).padStart(2, "0");

// «30.11.2026»
export const formatDay = (timestamp: number): string => {
    const date = new Date(timestamp);
    return `${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}`;
};
