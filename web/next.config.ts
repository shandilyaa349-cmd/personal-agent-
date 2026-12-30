import type { NextConfig } from "next";
const config: NextConfig = { output: "export", trailingSlash: true, reactStrictMode:true, devIndicators:false, poweredByHeader:false, ...(process.env.PERSONAL_AGENT_BUILD_ID ? {generateBuildId:async()=>process.env.PERSONAL_AGENT_BUILD_ID!} : {}) };
export default config;
