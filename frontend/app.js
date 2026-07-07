const API_BASE = window.API_BASE || 'http://127.0.0.1:8001';

const state = {
  screen: 'menu',
  isDrawing: false,
  tool: 'pen',
  brushSize: 4,
  color: '#111827',
  currentImageId: null,
  editMode: false,
  page: 1,
};

let canvas = null;
let ctx = null;

function init() {
  canvas = document.getElementById('drawing-canvas');
  ctx = canvas.getContext('2d');

  document.getElementById('browse-btn').addEventListener('click', () => showScreen('gallery'));
  document.getElementById('draw-btn').addEventListener('click', () => startNewDrawing('draw'));
  document.getElementById('back-menu-btn').addEventListener('click', () => showScreen('menu'));
  document.getElementById('gallery-from-draw-btn').addEventListener('click', () => showScreen('gallery'));
  document.getElementById('back-menu-from-gallery-btn').addEventListener('click', () => showScreen('menu'));
  document.getElementById('draw-from-gallery-btn').addEventListener('click', () => startNewDrawing('draw'));

  document.getElementById('tool-select').addEventListener('change', (event) => {
    state.tool = event.target.value;
  });

  document.getElementById('color-input').addEventListener('input', (event) => {
    state.color = event.target.value;
  });

  document.getElementById('brush-size').addEventListener('input', (event) => {
    state.brushSize = Number(event.target.value);
  });

  document.getElementById('clear-canvas-btn').addEventListener('click', clearCanvas);
  document.getElementById('resize-canvas-btn').addEventListener('click', resizeCanvasFromInputs);
  document.getElementById('submit-draw-btn').addEventListener('click', submitDrawing);
  document.getElementById('prev-page-btn').addEventListener('click', () => loadImageList(state.page - 1));
  document.getElementById('next-page-btn').addEventListener('click', () => loadImageList(state.page + 1));

  canvas.addEventListener('pointerdown', startDrawing);
  canvas.addEventListener('pointermove', draw);
  window.addEventListener('pointerup', stopDrawing);

  resetCanvas();
  showScreen('menu');
}

function showScreen(screenName) {
  state.screen = screenName;
  document.querySelectorAll('.screen').forEach((screen) => screen.classList.remove('active'));
  document.getElementById(`${screenName}-screen`).classList.add('active');

  if (screenName === 'gallery') {
    loadImageList(1);
  }
}

function startNewDrawing(nextScreen = 'draw') {
  state.editMode = false;
  state.currentImageId = null;
  document.getElementById('draw-title').textContent = 'Create a new drawing';
  document.getElementById('image-name').value = '';
  document.getElementById('image-author').value = '';
  document.getElementById('draw-message').textContent = '';
  resetCanvas();
  showScreen(nextScreen);
}

function resetCanvas() {
  const width = Number(document.getElementById('canvas-width').value || 900);
  const height = Number(document.getElementById('canvas-height').value || 600);
  resizeCanvas(width, height);
}

function resizeCanvas(width, height) {
  const safeWidth = Math.max(300, Number(width) || 900);
  const safeHeight = Math.max(200, Number(height) || 600);
  canvas.width = safeWidth;
  canvas.height = safeHeight;
  ctx.clearRect(0, 0, safeWidth, safeHeight);
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, safeWidth, safeHeight);
  document.getElementById('canvas-width').value = safeWidth;
  document.getElementById('canvas-height').value = safeHeight;
}

function resizeCanvasFromInputs() {
  resizeCanvas(
    document.getElementById('canvas-width').value,
    document.getElementById('canvas-height').value
  );
}

function clearCanvas() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = 'white';
  ctx.fillRect(0, 0, canvas.width, canvas.height);
}

function startDrawing(event) {
  state.isDrawing = true;
  const pos = getCanvasPosition(event);
  ctx.beginPath();
  ctx.moveTo(pos.x, pos.y);
  ctx.lineWidth = state.brushSize;
  ctx.lineCap = 'round';
  ctx.lineJoin = 'round';
  ctx.strokeStyle = state.tool === 'eraser' ? 'white' : state.color;

  if (state.tool === 'eraser') {
    ctx.globalCompositeOperation = 'destination-out';
  } else {
    ctx.globalCompositeOperation = 'source-over';
  }

  ctx.lineTo(pos.x, pos.y);
  ctx.stroke();
}

function draw(event) {
  if (!state.isDrawing) return;
  const pos = getCanvasPosition(event);
  ctx.lineTo(pos.x, pos.y);
  ctx.stroke();
}

function stopDrawing() {
  state.isDrawing = false;
  ctx.beginPath();
}

function getCanvasPosition(event) {
  const rect = canvas.getBoundingClientRect();
  const scaleX = canvas.width / rect.width;
  const scaleY = canvas.height / rect.height;
  return {
    x: (event.clientX - rect.left) * scaleX,
    y: (event.clientY - rect.top) * scaleY,
  };
}

function canvasToMatrix() {
  const imageData = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const matrix = [];
  const { data } = imageData;

  for (let y = 0; y < canvas.height; y += 1) {
    const row = [];
    for (let x = 0; x < canvas.width; x += 1) {
      const idx = (y * canvas.width + x) * 4;
      row.push([data[idx], data[idx + 1], data[idx + 2], data[idx + 3]]);
    }
    matrix.push(row);
  }

  return matrix;
}

async function submitDrawing() {
  const name = document.getElementById('image-name').value.trim();
  const author = document.getElementById('image-author').value.trim();
  const messageBox = document.getElementById('draw-message');

  if (!name || !author) {
    messageBox.textContent = 'Please fill in both name and author.';
    return;
  }

  const matrix = canvasToMatrix();
  const payload = state.editMode
    ? {
        identifier: state.currentImageId,
        matrix,
        new_name: name,
        new_author: author,
      }
    : {
        matrix,
        name,
        author,
      };

  try {
    const response = await fetch(`${API_BASE}${state.editMode ? '/edit-draw' : '/draw'}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.detail || 'Unable to save the image.');
    }

    messageBox.textContent = state.editMode
      ? 'Image updated successfully.'
      : 'Image saved successfully.';
    state.editMode = false;
    state.currentImageId = result.data?.id || null;
    document.getElementById('draw-title').textContent = 'Create a new drawing';
    document.getElementById('image-name').value = '';
    document.getElementById('image-author').value = '';
    resetCanvas();
    await loadImageList(1);
    showScreen('gallery');
  } catch (error) {
    console.error(error);
    messageBox.textContent = error.message || 'Unexpected error while saving.';
  }
}

async function loadImageList(page) {
  const limit = 50;
  state.page = Math.max(1, page);
  const skip = (state.page - 1) * limit;
  const galleryList = document.getElementById('gallery-list');
  galleryList.innerHTML = '<p>Loading images...</p>';

  try {
    const response = await fetch(`${API_BASE}/images?skip=${skip}&limit=${limit}`);
    const data = await response.json();

    if (!response.ok) {
      throw new Error(data.detail || 'Unable to load images.');
    }

    galleryList.innerHTML = '';
    if (!data.images.length) {
      galleryList.innerHTML = '<p>No images yet.</p>';
      document.getElementById('page-indicator').textContent = `Page ${state.page}`;
      return;
    }

    data.images.forEach((image) => {
      const card = document.createElement('article');
      card.className = 'gallery-card';
      card.innerHTML = `
        <img src="${API_BASE}/image/${image.id}" alt="${image.name}" />
        <div class="card-info">
          <strong>${image.name}</strong>
          <span>by ${image.author}</span>
        </div>
      `;
      card.addEventListener('click', () => loadImageForEditing(image));
      galleryList.appendChild(card);
    });

    document.getElementById('page-indicator').textContent = `Page ${state.page}`;
    document.getElementById('prev-page-btn').disabled = state.page === 1;
    document.getElementById('next-page-btn').disabled = data.images.length < limit;
  } catch (error) {
    console.error(error);
    galleryList.innerHTML = '<p>Unable to load images.</p>';
  }
}

async function loadImageForEditing(image) {
  state.editMode = true;
  state.currentImageId = image.id;
  document.getElementById('draw-title').textContent = `Edit ${image.name}`;
  document.getElementById('image-name').value = image.name;
  document.getElementById('image-author').value = image.author;
  document.getElementById('draw-message').textContent = 'Loading image...';
  showScreen('draw');

  try {
    const galleryImage = document.querySelector(`.gallery-card img[alt="${image.name}"]`);
    if (galleryImage) {
      const targetWidth = galleryImage.naturalWidth || galleryImage.width || 900;
      const targetHeight = galleryImage.naturalHeight || galleryImage.height || 600;
      resizeCanvas(targetWidth, targetHeight);
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(galleryImage, 0, 0, canvas.width, canvas.height);
      document.getElementById('draw-message').textContent = '';
      return;
    }

    const img = new Image();
    img.crossOrigin = "Anonymous";
    img.onload = () => {
      const targetWidth = img.naturalWidth || img.width || 900;
      const targetHeight = img.naturalHeight || img.height || 600;
      resizeCanvas(targetWidth, targetHeight);
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      document.getElementById('draw-message').textContent = '';
    };
    img.onerror = () => {
      document.getElementById('draw-message').textContent = 'Unable to display this image.';
    };
    img.src = `${API_BASE}/image/${image.id}`;
    img.crossOrigin = "Anonymous";
  } catch (error) {
    console.error(error);
    document.getElementById('draw-message').textContent = error.message || 'Unable to load image.';
  }
}

window.addEventListener('DOMContentLoaded', init);
