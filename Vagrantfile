# -*- mode: ruby -*-
# vi: set ft=ruby :
# Orquestación reproducible de dos máquinas virtuales en Oracle VirtualBox
# para el Mensajero WebRTC Distribuido (UTP - Sistemas Distribuidos).

Vagrant.configure("2") do |config|
  config.vm.box = "ubuntu/jammy64"

  # Carpeta compartida del proyecto dentro de ambas VMs
  config.vm.synced_folder ".", "/opt/mensajero_webrtc", type: "virtualbox"

  # VM 1: nodo-a (192.168.1.38)
  config.vm.define "nodo-a" do |node_a|
    node_a.vm.hostname = "nodo-a"
    node_a.vm.network "private_network", ip: "192.168.1.38"
    node_a.vm.provider "virtualbox" do |vb|
      vb.name = "webrtc-nodo-a"
      vb.cpus = 2
      vb.memory = 1024
    end
    node_a.vm.provision "shell", path: "deploy/provision_vm.sh", args: ["nodo-a", "192.168.1.38", "192.168.1.39"]
  end

  # VM 2: nodo-b (192.168.1.39)
  config.vm.define "nodo-b" do |node_b|
    node_b.vm.hostname = "nodo-b"
    node_b.vm.network "private_network", ip: "192.168.1.39"
    node_b.vm.provider "virtualbox" do |vb|
      vb.name = "webrtc-nodo-b"
      vb.cpus = 2
      vb.memory = 2048
    end
    node_b.vm.provision "shell", path: "deploy/provision_vm.sh", args: ["nodo-b", "192.168.1.39", "192.168.1.38"]
  end
end
