import namesDoc from "../../nostr.json";
import relaysDoc from "../../../relays.json";
import { handleRequest } from "./nip05.js";

export default {
  fetch(request) {
    return handleRequest(request, namesDoc, relaysDoc);
  },
};
