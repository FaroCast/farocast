import { redirect } from "next/navigation";

// Media became Images (generate, search the web, collection); old links and the navigation land there.
export default function Media() {
  redirect("/studio/images");
}
