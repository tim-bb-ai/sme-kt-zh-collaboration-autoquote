import type { FunctionComponent, ReactNode } from "react";
import { cn } from "@/lib/utils";

interface Props {
    children: ReactNode;
    className?: string;
}

export const SectionLabel: FunctionComponent<Props> = (props: Props) => {
    const { children, className } = props;

    return <span className={cn("text-xs leading-4 font-semibold text-muted-foreground", className)}>{children}</span>;
};
