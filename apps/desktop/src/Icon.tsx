export type IconName = "document" | "upload" | "home" | "database" | "vault" | "settings" | "help" | "pointer" | "arrow" | "plus" | "edit" | "trash" | "folder" | "users" | "office" | "search" | "check" | "phrases" | "split" | "expand" | "scope" | "shield";

export function Icon({ name }: { name: IconName }) {
  const paths: Record<IconName, React.ReactNode> = {
    help: <><circle cx="12" cy="12" r="9" /><path d="M9.5 9a2.5 2.5 0 1 1 4.3 1.8c-1 .9-1.8 1.3-1.8 2.7m0 3h.01" /></>,
    pointer: <path d="m5 3 13 10-6 1-3 5-4-16Z" />,
    document: <><path d="M14 3H5v18h14V8Z" /><path d="M14 3v5h5M8 12h8M8 16h6" /></>,
    upload: <><path d="M12 16V3m-5 5 5-5 5 5M4 16v5h16v-5" /></>,
    home: <><path d="m3 10 9-7 9 7" /><path d="M5 9v12h5v-7h4v7h5V9" /></>,
    shield: <><path d="M12 3 20 6v5c0 4.5-3 8-8 10-5-2-8-5.5-8-10V6z" /><path d="m9 12 2 2 4-4" /></>,
    database: <><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0" /></>,
    vault: <><rect x="3" y="3" width="18" height="18" rx="3" /><circle cx="12" cy="11" r="3" /><path d="M12 14v3" /></>,
    settings: <><polygon points="9.98,4.47 10.26,2.15 13.74,2.15 14.02,4.47 15.9,5.25 17.74,3.81 20.19,6.26 18.75,8.1 19.53,9.98 21.85,10.26 21.85,13.74 19.53,14.02 18.75,15.9 20.19,17.74 17.74,20.19 15.9,18.75 14.02,19.53 13.74,21.85 10.26,21.85 9.98,19.53 8.1,18.75 6.26,20.19 3.81,17.74 5.25,15.9 4.47,14.02 2.15,13.74 2.15,10.26 4.47,9.98 5.25,8.1 3.81,6.26 6.26,3.81 8.1,5.25" /><circle cx="12" cy="12" r="3.1" /></>,
    arrow: <><path d="M4 12h16m-6-6 6 6-6 6" /></>,
    plus: <path d="M12 5v14M5 12h14" />,
    edit: <path d="m14.5 5.5 4 4M4 20l4.5-1 11-11a2.8 2.8 0 0 0-4-4l-11 11z" />,
    folder: <><path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v2" /><path d="M3 8h18l-3 12H2Z" /></>,
    users: <><circle cx="9" cy="7" r="4" /><path d="M2 21v-3a6 6 0 0 1 12 0v3M17 3a4 4 0 0 1 0 8M18 15a5 5 0 0 1 4 5v1" /></>,
    office: <><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M9 7h.01M15 7h.01M9 11h.01M15 11h.01M9 15h.01M15 15h.01M10 21v-3h4v3" /></>,
    search: <><circle cx="10" cy="10" r="7" /><path d="m15 15 6 6" /></>,
    scope: <><path d="M8 4H4v4m12-4h4v4M4 16v4h4m12-4v4h-4" /><path className="scope-scan-line" d="M7 12h10" /></>,
    split: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="M12 5v14" /></>,
    expand: <path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5" />,
    check: <path d="m5 12 4 4L20 5" />,
    phrases: <><path d="M5 14h5V6H3v8c0 4 2 5 5 5M17 14h5V6h-7v8c0 4 2 5 5 5" /></>,
    trash: <><path d="M4 6h16M9 6V4h6v2m-9 0 1 13a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-13" /><path d="M10 10v7m4-7v7" /></>,
  };
  return <svg className={name === "pointer" ? "help-pointer" : undefined} width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}
