import { redirect } from "next/navigation";

export default function AdminModelsRedirect() {
  redirect("/dashboard/models");
}
