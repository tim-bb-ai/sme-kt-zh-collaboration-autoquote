const MAIL_EXTENSIONS = [".msg", ".eml"];

// For the accept attribute of a file input.
export const MAIL_FILE_TYPES = MAIL_EXTENSIONS.join(",");

export const isMailFile = (file: File): boolean => MAIL_EXTENSIONS.some((extension) => file.name.toLowerCase().endsWith(extension));
