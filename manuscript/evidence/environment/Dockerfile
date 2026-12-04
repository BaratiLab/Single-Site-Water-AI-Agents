FROM debian:bookworm-slim AS lammps-build
ARG LAMMPS_TAG=stable_22Jul2025_update3
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates cmake g++ git ninja-build python3 python3-dev && rm -rf /var/lib/apt/lists/*
RUN git clone --branch ${LAMMPS_TAG} --depth 1 https://github.com/lammps/lammps.git /src/lammps
RUN cmake -S /src/lammps/cmake -B /build -G Ninja -D BUILD_SHARED_LIBS=ON -D BUILD_MPI=OFF -D BUILD_OMP=OFF -D PKG_MANYBODY=ON -D PKG_PLUGIN=ON -D CMAKE_BUILD_TYPE=Release -D CMAKE_INSTALL_PREFIX=/opt/lammps && cmake --build /build --target install -j2
RUN python3 -m pip wheel --no-deps --wheel-dir /wheels /src/lammps/python
WORKDIR /work
COPY . /work
RUN scripts/build_c34_linux.sh /opt/lammps /opt/lammps/lib/cg_joint_rebuilt.so /src/lammps/src/STUBS

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends g++ libstdc++6 python3 python3-pip && rm -rf /var/lib/apt/lists/*
COPY --from=lammps-build /opt/lammps /opt/lammps
COPY --from=lammps-build /wheels /wheels
ENV PATH=/opt/lammps/bin:$PATH LD_LIBRARY_PATH=/opt/lammps/lib
WORKDIR /work
COPY . /work
RUN python3 -m pip install --break-system-packages --no-cache-dir /wheels/*.whl .
CMD ["waterpot", "env", "doctor"]
