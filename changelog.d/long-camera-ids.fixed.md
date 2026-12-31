- A connected assistant can put a camera with a long entity id on a screen. The picture's key is `<entity>.entity_picture`
  and a key has 32 characters, so an id over 17 left no room and the assistant had to leave the picture out. Such a
  camera, and a media player or a weather entity whose values had no room, is now offered under the short name Home
  Assistant already gives other long ids. Existing screens stay as they are.
