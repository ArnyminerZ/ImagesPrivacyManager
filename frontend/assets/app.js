const { createApp, ref, reactive, computed, onMounted, onUnmounted } = Vue;

// ── API helper ────────────────────────────────────────────────────────────────
const api = {
  async request(method, path, body = null) {
    const token = localStorage.getItem("token");
    const headers = {};
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (body) headers["Content-Type"] = "application/json";

    const res = await fetch(path, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
    });

    if (res.status === 401) {
      localStorage.removeItem("token");
      localStorage.removeItem("user");
      go("#/login");
      throw new Error("Sesión expirada");
    }
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail || `Error ${res.status}`);
    }
    if (res.status === 204) return null;
    return res.json();
  },
  get:    (path) => api.request("GET", path),
  post:   (path, body) => api.request("POST", path, body),
  patch:  (path, body) => api.request("PATCH", path, body),
  delete: (path) => api.request("DELETE", path),
};

function xhrUpload(path, file) {
  return new Promise((resolve, reject) => {
    const token = localStorage.getItem("token");
    const xhr = new XMLHttpRequest();
    const fd = new FormData();
    fd.append("file", file);
    xhr.open("POST", path);
    if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
      else reject(new Error((JSON.parse(xhr.responseText || "{}")).detail || `Error ${xhr.status}`));
    };
    xhr.onerror = () => reject(new Error("Error de red"));
    xhr.send(fd);
  });
}

async function uploadConcurrent(files, urlFn, concurrency, onEach) {
  const queue = Array.from(files);
  const results = [];
  let idx = 0;
  async function worker() {
    while (idx < queue.length) {
      const i = idx++;
      const file = queue[i];
      try {
        const result = await xhrUpload(urlFn(), file);
        results.push({ ok: true, file, result });
      } catch (err) {
        results.push({ ok: false, file, error: err.message });
      }
      if (onEach) onEach(results.length, queue.length);
    }
  }
  await Promise.all(Array.from({ length: Math.min(concurrency, queue.length) }, worker));
  return results;
}

// ── Hash routing ──────────────────────────────────────────────────────────────
function go(hash) {
  history.pushState(null, "", hash);
  window.dispatchEvent(new PopStateEvent("popstate"));
}

function parseHash() {
  const h = window.location.hash || "#/";
  const parts = h.replace(/^#\//, "").split("/").filter(Boolean);
  return { root: parts[0] || "", parts };
}

// ── Main app ──────────────────────────────────────────────────────────────────
createApp({
  setup() {
    // ── State ─────────────────────────────────────────────────────────────────
    const view = ref("login");
    const user = ref(JSON.parse(localStorage.getItem("user") || "null"));
    const toast = reactive({ msg: "", type: "info", visible: false });
    const loading = ref(false);

    // Member view
    const albums = ref([]);
    const currentAlbum = ref(null);
    const albumPhotos = ref([]);
    const albumTotal = ref(0);
    const albumPage = ref(1);
    const loadingMore = ref(false);

    // Photo viewer
    const currentPhoto = ref(null);
    const photoFaces = ref([]);
    const imgSize = reactive({ natW: 0, natH: 0, dispW: 0, dispH: 0 });

    // Admin
    const adminTab = ref("albums");
    const adminAlbums = ref([]);
    const adminViewAlbum = ref(null);
    const adminAlbumPhotos = ref([]);

    // Admin photo detail modal
    const adminPhotoModal = ref(null);
    const adminPhotoFaces = ref([]);
    const modalImgLoaded = ref(false);
    const reprocess = reactive({ min_confidence: 0.5, model_selection: 1, running: false });

    // Upload
    const uploadProgress = reactive({ done: 0, total: 0, running: false, errors: [] });
    const uploadAlbumId = ref(null);

    // Album form (create / edit)
    const showAlbumForm = ref(false);
    const albumForm = reactive({ id: null, name: "", description: "", publish_date: "" });

    // Members
    const members = ref([]);
    const newMember = reactive({ numero_socio: "", nombre: "" });
    const memberCsvFile = ref(null);
    const importResult = ref(null);

    // Login
    const loginForm = reactive({ numero_socio: "", nombre: "", error: "" });
    const adminForm = reactive({ username: "", password: "", error: "" });
    const loginTab = ref("member");

    // ── Toast ──────────────────────────────────────────────────────────────────
    let toastTimer = null;
    function showToast(msg, type = "info") {
      Object.assign(toast, { msg, type, visible: true });
      clearTimeout(toastTimer);
      toastTimer = setTimeout(() => (toast.visible = false), 3500);
    }

    // ── Auth ───────────────────────────────────────────────────────────────────
    async function memberLogin() {
      loginForm.error = "";
      try {
        const data = await api.post("/auth/login", {
          numero_socio: parseInt(loginForm.numero_socio),
          nombre: loginForm.nombre,
        });
        localStorage.setItem("token", data.access_token);
        const u = { type: "member", ...data.member };
        localStorage.setItem("user", JSON.stringify(u));
        user.value = u;
        go("#/albums");
      } catch (e) { loginForm.error = e.message; }
    }

    async function adminLogin() {
      adminForm.error = "";
      try {
        const data = await api.post("/auth/admin/login", {
          username: adminForm.username,
          password: adminForm.password,
        });
        localStorage.setItem("token", data.access_token);
        const u = { type: "admin" };
        localStorage.setItem("user", JSON.stringify(u));
        user.value = u;
        go("#/admin/albums");
      } catch (e) { adminForm.error = e.message; }
    }

    function logout() {
      localStorage.removeItem("token");
      localStorage.removeItem("user");
      user.value = null;
      go("#/login");
    }

    // ── Member: albums & photos ────────────────────────────────────────────────
    async function loadAlbums() {
      loading.value = true;
      try { albums.value = await api.get("/albums"); }
      catch (e) { showToast(e.message, "error"); }
      finally { loading.value = false; }
    }

    async function openAlbum(albumId) {
      loading.value = true;
      albumPage.value = 1;
      albumPhotos.value = [];
      try {
        currentAlbum.value = await api.get(`/albums/${albumId}`);
        const data = await api.get(`/albums/${albumId}/photos?page=1&per_page=50`);
        albumPhotos.value = data.photos;
        albumTotal.value = data.total;
        view.value = "album";
      } catch (e) { showToast(e.message, "error"); }
      finally { loading.value = false; }
    }

    async function loadMorePhotos() {
      if (loadingMore.value || albumPhotos.value.length >= albumTotal.value) return;
      loadingMore.value = true;
      try {
        albumPage.value++;
        const data = await api.get(
          `/albums/${currentAlbum.value.id}/photos?page=${albumPage.value}&per_page=50`
        );
        albumPhotos.value.push(...data.photos);
      } catch (e) { showToast(e.message, "error"); }
      finally { loadingMore.value = false; }
    }

    async function openPhoto(photo) {
      currentPhoto.value = { ...photo, ts: Date.now() };
      photoFaces.value = [];
      imgSize.natW = photo.image_width || 0;
      imgSize.natH = photo.image_height || 0;
      view.value = "photo";
      try {
        const data = await api.get(`/photos/${photo.id}/faces`);
        photoFaces.value = data.faces;
        if (data.image_width) { imgSize.natW = data.image_width; imgSize.natH = data.image_height; }
      } catch (e) { showToast(e.message, "error"); }
    }

    async function loadPhotoAndOpen(photoId) {
      try {
        const photo = await api.get(`/photos/${photoId}`);
        if (!currentAlbum.value || currentAlbum.value.id !== photo.album_id) {
          currentAlbum.value = await api.get(`/albums/${photo.album_id}`);
          const data = await api.get(`/albums/${photo.album_id}/photos?page=1&per_page=50`);
          albumPhotos.value = data.photos;
          albumTotal.value = data.total;
        }
        await openPhoto(photo);
      } catch (e) { showToast(e.message, "error"); view.value = "albums"; }
    }

    function onImageLoad(event) {
      const img = event.target;
      imgSize.natW = img.naturalWidth || imgSize.natW;
      imgSize.natH = img.naturalHeight || imgSize.natH;
      imgSize.dispW = img.clientWidth;
      imgSize.dispH = img.clientHeight;
    }

    function onResize() {
      const img = document.querySelector("#photo-img");
      if (img) { imgSize.dispW = img.clientWidth; imgSize.dispH = img.clientHeight; }
    }

    const scaledFaces = computed(() => {
      if (!imgSize.natW || !imgSize.dispW) return [];
      const sx = imgSize.dispW / imgSize.natW;
      const sy = imgSize.dispH / imgSize.natH;
      return photoFaces.value.map((f) => ({
        ...f,
        left: f.x * sx, top: f.y * sy,
        width: f.width * sx, height: f.height * sy,
      }));
    });

    async function censorFace(face) {
      if (user.value?.type !== "member") return showToast("Solo los socios pueden censurar caras", "error");
      if (face.is_censored) return;
      try {
        await api.post(`/photos/${currentPhoto.value.id}/censor`, { face_id: face.id });
        face.is_censored = true;
        currentPhoto.value = { ...currentPhoto.value, ts: Date.now() };
        showToast("Cara censurada", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    async function uncensorFace(face) {
      if (!face.is_censored) return;
      try {
        await api.delete(`/photos/${currentPhoto.value.id}/censor/${face.id}`);
        face.is_censored = false;
        currentPhoto.value = { ...currentPhoto.value, ts: Date.now() };
        showToast("Censura retirada", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    // ── Admin: albums ─────────────────────────────────────────────────────────
    async function loadAdminData() {
      try { adminAlbums.value = await api.get("/albums"); }
      catch (e) { showToast(e.message, "error"); }
    }

    function openAlbumForm(album = null) {
      Object.assign(albumForm, album
        ? { id: album.id, name: album.name, description: album.description || "",
            publish_date: album.publish_date ? album.publish_date.substring(0, 10) : "" }
        : { id: null, name: "", description: "", publish_date: "" }
      );
      showAlbumForm.value = true;
    }

    async function saveAlbum() {
      if (!albumForm.name.trim()) return;
      try {
        const payload = {
          name: albumForm.name,
          description: albumForm.description || null,
          publish_date: albumForm.publish_date || null,
        };
        if (albumForm.id) {
          const updated = await api.patch(`/admin/albums/${albumForm.id}`, payload);
          const idx = adminAlbums.value.findIndex((a) => a.id === updated.id);
          if (idx >= 0) Object.assign(adminAlbums.value[idx], updated);
          showToast("Álbum actualizado", "success");
        } else {
          const created = await api.post("/admin/albums", payload);
          adminAlbums.value.unshift({ ...created, photo_count: 0, cover: null, is_scheduled: false });
          showToast("Álbum creado", "success");
        }
        showAlbumForm.value = false;
      } catch (e) { showToast(e.message, "error"); }
    }

    async function deleteAlbum(albumId) {
      if (!confirm("¿Eliminar este álbum y todas sus fotos?")) return;
      try {
        await api.delete(`/admin/albums/${albumId}`);
        adminAlbums.value = adminAlbums.value.filter((a) => a.id !== albumId);
        if (adminViewAlbum.value?.id === albumId) { adminViewAlbum.value = null; adminAlbumPhotos.value = []; }
        showToast("Álbum eliminado", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    // ── Admin: photo browser ──────────────────────────────────────────────────
    async function openAdminAlbum(albumId) {
      adminViewAlbum.value = adminAlbums.value.find((a) => a.id === albumId) || { id: albumId, name: "..." };
      uploadAlbumId.value = albumId;
      adminAlbumPhotos.value = [];
      adminTab.value = "fotos";
      go(`#/admin/fotos/${albumId}`);
      await refreshAdminPhotos(albumId);
    }

    async function refreshAdminPhotos(albumId) {
      try {
        const data = await api.get(`/albums/${albumId}/photos?per_page=200`);
        adminAlbumPhotos.value = data.photos;
        const idx = adminAlbums.value.findIndex((a) => a.id === albumId);
        if (idx >= 0) {
          adminAlbums.value[idx].photo_count = data.total;
          if (!adminAlbums.value[idx].cover && data.photos.length > 0)
            adminAlbums.value[idx].cover = data.photos[0].url;
        }
      } catch (e) { showToast(e.message, "error"); }
    }

    async function openAdminPhotoDetail(photo) {
      adminPhotoModal.value = { ...photo };
      adminPhotoFaces.value = [];
      modalImgLoaded.value = false;
      reprocess.min_confidence = 0.5;
      reprocess.model_selection = 1;
      try {
        const data = await api.get(`/admin/photos/${photo.id}/faces`);
        adminPhotoFaces.value = data.faces;
        if (data.image_width) {
          adminPhotoModal.value.image_width = data.image_width;
          adminPhotoModal.value.image_height = data.image_height;
        }
        adminPhotoModal.value.processing_status = data.processing_status;
        adminPhotoModal.value.social_media_posted = data.social_media_posted;
      } catch (e) { showToast(e.message, "error"); }
    }

    // Scaled face overlays inside the admin modal image
    const adminModalScaledFaces = computed(() => {
      if (!adminPhotoModal.value || !adminPhotoFaces.value.length || !modalImgLoaded.value) return [];
      const img = document.querySelector("#admin-modal-img");
      if (!img) return [];
      const natW = adminPhotoModal.value.image_width;
      const natH = adminPhotoModal.value.image_height;
      if (!natW) return [];
      const sx = img.clientWidth / natW;
      const sy = img.clientHeight / natH;
      return adminPhotoFaces.value.map((f) => ({
        ...f,
        left: f.x * sx, top: f.y * sy,
        width: f.width * sx, height: f.height * sy,
      }));
    });

    function onModalImgLoad() { modalImgLoaded.value = true; }

    async function reprocessPhoto() {
      if (!adminPhotoModal.value) return;
      reprocess.running = true;
      const photoId = adminPhotoModal.value.id;
      try {
        await api.post(`/admin/photos/${photoId}/reprocess`, {
          min_confidence: reprocess.min_confidence,
          model_selection: reprocess.model_selection,
        });
        adminPhotoModal.value.processing_status = "pending";
        adminPhotoFaces.value = [];
        showToast("Re-detección iniciada…", "info");

        // Poll until done
        const poll = setInterval(async () => {
          try {
            const data = await api.get(`/admin/photos/${photoId}/faces`);
            if (data.processing_status === "done" || data.processing_status === "error") {
              clearInterval(poll);
              if (adminPhotoModal.value?.id === photoId) {
                adminPhotoFaces.value = data.faces;
                adminPhotoModal.value.processing_status = data.processing_status;
              }
              const idx = adminAlbumPhotos.value.findIndex((p) => p.id === photoId);
              if (idx >= 0) adminAlbumPhotos.value[idx].processing_status = data.processing_status;
              showToast(`Detectadas ${data.faces.length} cara(s)`, "success");
            }
          } catch { clearInterval(poll); }
        }, 2000);
      } catch (e) { showToast(e.message, "error"); }
      finally { reprocess.running = false; }
    }

    async function toggleSocial(photo) {
      try {
        const res = await api.post(`/admin/photos/${photo.id}/social`);
        photo.social_media_posted = res.social_media_posted;
        if (adminPhotoModal.value?.id === photo.id)
          adminPhotoModal.value.social_media_posted = res.social_media_posted;
      } catch (e) { showToast(e.message, "error"); }
    }

    async function deletePhoto(photoId) {
      if (!confirm("¿Eliminar esta foto permanentemente?")) return;
      try {
        await api.delete(`/admin/photos/${photoId}`);
        adminAlbumPhotos.value = adminAlbumPhotos.value.filter((p) => p.id !== photoId);
        if (adminPhotoModal.value?.id === photoId) adminPhotoModal.value = null;
        showToast("Foto eliminada", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    // ── Admin: upload ─────────────────────────────────────────────────────────
    async function startUpload(albumId, files) {
      if (!albumId || !files?.length) return;
      Object.assign(uploadProgress, { done: 0, total: files.length, running: true, errors: [] });

      const results = await uploadConcurrent(
        files,
        () => `/admin/albums/${albumId}/photos`,
        5,
        (done, total) => { uploadProgress.done = done; uploadProgress.total = total; }
      );

      const failed = results.filter((r) => !r.ok);
      uploadProgress.errors = failed.map((r) => `${r.file.name}: ${r.error}`);
      uploadProgress.running = false;

      // Inject uploaded photos directly into the visible list
      const added = results.filter((r) => r.ok).map((r) => r.result);
      adminAlbumPhotos.value.push(...added);

      const idx = adminAlbums.value.findIndex((a) => a.id === albumId);
      if (idx >= 0) {
        adminAlbums.value[idx].photo_count = adminAlbumPhotos.value.length;
        if (!adminAlbums.value[idx].cover && added.length > 0)
          adminAlbums.value[idx].cover = added[0].url;
      }

      showToast(
        `${results.length - failed.length}/${results.length} fotos subidas`,
        failed.length ? "error" : "success"
      );
    }

    function onFileDrop(event, albumId) {
      event.preventDefault();
      const files = event.dataTransfer?.files || event.target?.files;
      if (files?.length) startUpload(albumId, files);
    }

    // ── Admin: members ────────────────────────────────────────────────────────
    async function loadMembers() {
      try { members.value = await api.get("/admin/members"); }
      catch (e) { showToast(e.message, "error"); }
    }

    async function addMember() {
      if (!newMember.numero_socio || !newMember.nombre.trim()) return;
      try {
        const m = await api.post("/admin/members", {
          numero_socio: parseInt(newMember.numero_socio),
          nombre: newMember.nombre.trim(),
        });
        members.value.push(m);
        members.value.sort((a, b) => a.numero_socio - b.numero_socio);
        newMember.numero_socio = "";
        newMember.nombre = "";
        showToast("Socio añadido", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    async function importCsv() {
      if (!memberCsvFile.value) return;
      importResult.value = null;
      const fd = new FormData();
      fd.append("file", memberCsvFile.value);
      try {
        const res = await fetch("/admin/members/import", {
          method: "POST",
          headers: { Authorization: `Bearer ${localStorage.getItem("token")}` },
          body: fd,
        });
        importResult.value = await res.json();
        await loadMembers();
        showToast(`${importResult.value.imported} socios importados`, "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    async function deleteMember(id) {
      if (!confirm("¿Eliminar este socio?")) return;
      try {
        await api.delete(`/admin/members/${id}`);
        members.value = members.value.filter((m) => m.id !== id);
        showToast("Socio eliminado", "success");
      } catch (e) { showToast(e.message, "error"); }
    }

    // ── Admin tab navigation ──────────────────────────────────────────────────
    function setAdminTab(tab) {
      adminTab.value = tab;
      go(`#/admin/${tab}`);
      if (tab === "socios") loadMembers();
      if (tab === "albums") { loadAdminData(); adminViewAlbum.value = null; }
    }

    // ── Hash routing ───────────────────────────────────────────────────────────
    async function applyHash() {
      const { root, parts } = parseHash();

      if (!user.value) { view.value = "login"; return; }

      if (!root || root === "login") {
        if (user.value.type === "admin") { adminTab.value = "albums"; await loadAdminData(); view.value = "admin"; }
        else { await loadAlbums(); view.value = "albums"; }
        return;
      }

      if (root === "albums") { await loadAlbums(); view.value = "albums"; return; }

      if (root === "album" && parts[1]) { await openAlbum(parseInt(parts[1])); return; }

      if (root === "photo" && parts[1]) { await loadPhotoAndOpen(parseInt(parts[1])); return; }

      if (root === "admin") {
        if (user.value.type !== "admin") { go("#/login"); return; }
        view.value = "admin";
        const tab = parts[1] || "albums";
        adminTab.value = tab;

        if (tab === "albums") {
          await loadAdminData();
        } else if (tab === "fotos") {
          await loadAdminData();
          if (parts[2]) {
            const aid = parseInt(parts[2]);
            adminViewAlbum.value = adminAlbums.value.find((a) => a.id === aid) || { id: aid, name: "..." };
            uploadAlbumId.value = aid;
            await refreshAdminPhotos(aid);
          }
        } else if (tab === "socios") {
          await loadMembers();
        }
        return;
      }

      go(user.value.type === "admin" ? "#/admin/albums" : "#/albums");
    }

    // ── Formatting ─────────────────────────────────────────────────────────────
    function fmtDate(iso) {
      if (!iso) return "";
      return new Date(iso).toLocaleString("es-ES", {
        day: "2-digit", month: "short", year: "numeric",
        hour: "2-digit", minute: "2-digit",
      });
    }

    function fmtDateOnly(iso) {
      if (!iso) return "";
      return new Date(iso).toLocaleDateString("es-ES", {
        day: "2-digit", month: "long", year: "numeric",
      });
    }

    // ── Lifecycle ──────────────────────────────────────────────────────────────
    onMounted(() => {
      window.addEventListener("popstate", applyHash);
      window.addEventListener("resize", onResize);
      applyHash();
    });

    onUnmounted(() => {
      window.removeEventListener("popstate", applyHash);
      window.removeEventListener("resize", onResize);
    });

    return {
      view, user, toast, loading,
      loginForm, adminForm, loginTab,
      albums, currentAlbum, albumPhotos, albumTotal, loadingMore,
      currentPhoto, photoFaces, scaledFaces, imgSize,
      adminTab, adminAlbums, adminViewAlbum, adminAlbumPhotos,
      adminPhotoModal, adminPhotoFaces, adminModalScaledFaces,
      reprocess, uploadProgress, uploadAlbumId,
      showAlbumForm, albumForm,
      members, newMember, memberCsvFile, importResult,
      memberLogin, adminLogin, logout,
      loadAlbums, openAlbum, loadMorePhotos,
      openPhoto, onImageLoad, censorFace, uncensorFace,
      loadAdminData, openAlbumForm, saveAlbum, deleteAlbum,
      openAdminAlbum, openAdminPhotoDetail, onModalImgLoad,
      reprocessPhoto, toggleSocial, deletePhoto,
      startUpload, onFileDrop,
      loadMembers, addMember, importCsv, deleteMember,
      setAdminTab, go, fmtDate, fmtDateOnly,
    };
  },
}).mount("#app");
