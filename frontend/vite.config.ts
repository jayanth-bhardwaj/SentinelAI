import {defineConfig} from "vite"
export default defineConfig({server:{proxy:{"/api":"http://127.0.0.1:8100","/v1":"http://127.0.0.1:8100"}}})
