import type { Metadata,Viewport } from "next";
import "./globals.css";
import {PwaRegistration} from "./pwa";
export const metadata:Metadata = {title:"Personal Agent | Local workspace",description:"Private local assistant workspace",manifest:"/manifest.webmanifest",icons:{icon:"/agent-icon-192.png"}};
export const viewport:Viewport={themeColor:"#181921"};
export default function RootLayout({children}:{children:React.ReactNode}) {return <html lang="en"><body><PwaRegistration/>{children}</body></html>}
